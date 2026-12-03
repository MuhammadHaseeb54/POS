"""Receipt generation (58mm, 80mm thermal PDF, A4 PDF, text preview, ESC/POS print)."""

from __future__ import annotations

import os
from pathlib import Path
from textwrap import wrap

try:
    from escpos.printer import Dummy, File as EscposFile, Network, Serial, Usb
except ImportError:  # Optional on serverless/web-only deployments
    Dummy = EscposFile = Network = Serial = Usb = None  # type: ignore[assignment]
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas

from config.settings import (
    BUSINESS,
    DEFAULT_RECEIPT_LAYOUT,
    ESCPOS_CONFIG,
    RECEIPTS_DIR,
    RECEIPT_LAYOUTS,
    ensure_directories,
)
from database.models import Sale
from utils.money import format_pkr


class ReceiptError(RuntimeError):
    """Raised when generating or printing a receipt fails."""


class ReceiptService:
    """Handles receipt text formatting, ReportLab PDF rendering, and ESC/POS printing."""

    def __init__(self, output_dir: Path | None = None) -> None:
        ensure_directories()
        self.output_dir = output_dir or RECEIPTS_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_layout(layout: str) -> str:
        clean = (layout or DEFAULT_RECEIPT_LAYOUT).strip()
        # Normalize case-insensitively for a4 vs A4
        for allowed in RECEIPT_LAYOUTS:
            if clean.lower() == allowed.lower():
                return allowed
        raise ReceiptError(
            f"Unsupported receipt layout '{layout}'. Choose from {', '.join(RECEIPT_LAYOUTS)}."
        )

    def format_text_receipt(self, sale: Sale, layout: str = "80mm") -> str:
        """Build a clean fixed-width text preview suitable for 58mm, 80mm, or A4 preview."""
        resolved = self._validate_layout(layout)
        width = 32 if resolved == "58mm" else 44
        sep = "-" * width
        double_sep = "=" * width

        lines: list[str] = [
            BUSINESS.receipt_header_name.center(width),
            BUSINESS.address_line_1.center(width),
            BUSINESS.address_line_2.center(width),
            f"Contact: {BUSINESS.contact}".center(width),
            double_sep,
            f"Receipt No: {sale.bill_number}",
            f"Date/Time : {sale.created_at.strftime('%Y-%m-%d %I:%M %p')}",
            sep,
        ]

        if resolved == "58mm":
            lines.append(f"{'Product':<14} {'Qty':>3} {'Price':>6} {'Total':>6}")
            lines.append(sep)
            for item in sale.items:
                name_parts = wrap(item.product_name, width=width) or [""]
                lines.append(name_parts[0])
                for extra in name_parts[1:]:
                    lines.append(extra)
                unit_str = f"{item.unit_price_pkr:.0f}"
                total_str = f"{item.line_total_pkr:.0f}"
                lines.append(
                    f"{'':<14} {item.quantity:>3} {unit_str:>6} {total_str:>6}"
                )
        else:
            lines.append(f"{'Product':<18} {'Qty':>4} {'Price':>9} {'Total':>10}")
            lines.append(sep)
            for item in sale.items:
                name_parts = wrap(item.product_name, width=18) or [""]
                unit_str = f"{item.unit_price_pkr:.2f}"
                total_str = f"{item.line_total_pkr:.2f}"
                lines.append(
                    f"{name_parts[0]:<18} {item.quantity:>4} {unit_str:>9} {total_str:>10}"
                )
                for extra in name_parts[1:]:
                    lines.append(f"  {extra}")

        lines.extend(
            [
                sep,
                self._kv_line("Subtotal:", format_pkr(sale.subtotal_paisa), width),
                self._kv_line("Discount:", format_pkr(sale.discount_paisa), width),
                double_sep,
                self._kv_line("Grand Total:", format_pkr(sale.grand_total_paisa), width),
                sep,
                self._kv_line("Payment Method:", sale.payment_method, width),
                self._kv_line("Paid Amount:", format_pkr(sale.amount_received_paisa), width),
                self._kv_line("Change:", format_pkr(sale.change_return_paisa), width),
                double_sep,
                "Thank You For Shopping!".center(width),
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _kv_line(label: str, value: str, width: int) -> str:
        space = max(1, width - len(label) - len(value))
        return f"{label}{' ' * space}{value}"

    def generate_pdf_receipt(
        self,
        sale: Sale,
        layout: str = DEFAULT_RECEIPT_LAYOUT,
        output_path: Path | None = None,
    ) -> Path:
        """Render a receipt PDF in 58mm, 80mm thermal roll, or A4 sheet layout."""
        resolved = self._validate_layout(layout)
        target = output_path or (
            self.output_dir / f"{sale.bill_number}_{resolved}.pdf"
        )
        target.parent.mkdir(parents=True, exist_ok=True)

        if resolved == "A4":
            self._draw_a4_pdf(sale, target)
        else:
            width_mm = 58 if resolved == "58mm" else 80
            self._draw_thermal_pdf(sale, target, width_mm=width_mm)
        return target

    def _draw_thermal_pdf(self, sale: Sale, target: Path, *, width_mm: int) -> None:
        """Draw a dynamic-height thermal receipt PDF (58mm or 80mm wide)."""
        page_w = width_mm * mm
        margin = 3 * mm if width_mm == 58 else 4 * mm
        usable_w = page_w - (2 * margin)

        font_size_header = 9 if width_mm == 58 else 11
        font_size_body = 6.5 if width_mm == 58 else 8
        line_h = 3.5 * mm if width_mm == 58 else 4.2 * mm
        wrap_chars = 16 if width_mm == 58 else 24

        # Pre-calculate wrapped item lines to size page height accurately
        item_rows: list[tuple[list[str], int, str, str]] = []
        total_item_lines = 0
        for item in sale.items:
            wrapped_name = wrap(item.product_name, width=wrap_chars) or [item.product_name]
            total_item_lines += len(wrapped_name)
            item_rows.append(
                (
                    wrapped_name,
                    item.quantity,
                    f"{item.unit_price_pkr:.2f}",
                    f"{item.line_total_pkr:.2f}",
                )
            )

        # Static sections height + dynamic items height
        page_h = max(95 * mm, (72 * mm) + (total_item_lines * line_h) + (8 * mm))
        c = pdf_canvas.Canvas(str(target), pagesize=(page_w, page_h))

        y = page_h - 6 * mm
        cx = page_w / 2

        c.setFont("Helvetica-Bold", font_size_header)
        c.drawCentredString(cx, y, BUSINESS.receipt_header_name)
        y -= line_h

        c.setFont("Helvetica", font_size_body)
        c.drawCentredString(cx, y, BUSINESS.address_line_1)
        y -= line_h * 0.9
        c.drawCentredString(cx, y, BUSINESS.address_line_2)
        y -= line_h * 0.9
        c.drawCentredString(cx, y, f"Contact: {BUSINESS.contact}")
        y -= line_h

        c.setLineWidth(0.5)
        c.line(margin, y, page_w - margin, y)
        y -= line_h

        c.setFont("Helvetica-Bold", font_size_body)
        c.drawString(margin, y, f"Receipt #: {sale.bill_number}")
        y -= line_h * 0.9
        c.setFont("Helvetica", font_size_body)
        c.drawString(
            margin, y, f"Date: {sale.created_at.strftime('%Y-%m-%d %I:%M %p')}"
        )
        y -= line_h * 0.8

        c.line(margin, y, page_w - margin, y)
        y -= line_h

        # Table Header
        col_qty_x = margin + usable_w * 0.50
        col_price_x = margin + usable_w * 0.72
        col_total_x = page_w - margin

        c.setFont("Helvetica-Bold", font_size_body)
        c.drawString(margin, y, "Product")
        c.drawRightString(col_qty_x, y, "Qty")
        c.drawRightString(col_price_x, y, "Price")
        c.drawRightString(col_total_x, y, "Total")
        y -= line_h * 0.5
        c.line(margin, y, page_w - margin, y)
        y -= line_h

        c.setFont("Helvetica", font_size_body)
        for name_lines, qty, unit_str, total_str in item_rows:
            c.drawString(margin, y, name_lines[0])
            c.drawRightString(col_qty_x, y, str(qty))
            c.drawRightString(col_price_x, y, unit_str)
            c.drawRightString(col_total_x, y, total_str)
            y -= line_h
            for extra_line in name_lines[1:]:
                c.drawString(margin + 2 * mm, y, extra_line)
                y -= line_h

        c.line(margin, y + 1 * mm, page_w - margin, y + 1 * mm)
        y -= line_h * 0.8

        def draw_summary_row(label: str, value: str, *, bold: bool = False) -> None:
            nonlocal y
            c.setFont("Helvetica-Bold" if bold else "Helvetica", font_size_body)
            c.drawString(margin, y, label)
            c.drawRightString(col_total_x, y, value)
            y -= line_h

        draw_summary_row("Subtotal", format_pkr(sale.subtotal_paisa))
        draw_summary_row("Discount", format_pkr(sale.discount_paisa))
        c.line(margin, y + 1.5 * mm, page_w - margin, y + 1.5 * mm)
        draw_summary_row("Grand Total", format_pkr(sale.grand_total_paisa), bold=True)
        draw_summary_row("Payment Method", sale.payment_method)
        draw_summary_row("Paid Amount", format_pkr(sale.amount_received_paisa))
        draw_summary_row("Change", format_pkr(sale.change_return_paisa))

        y -= line_h * 0.4
        c.line(margin, y + 1.5 * mm, page_w - margin, y + 1.5 * mm)
        y -= line_h * 0.6

        c.setFont("Helvetica-Bold", font_size_body + 0.5)
        c.drawCentredString(cx, y, "Thank You For Shopping!")

        c.showPage()
        c.save()

    def _draw_a4_pdf(self, sale: Sale, target: Path) -> None:
        """Draw a clean branded A4 PDF invoice/receipt."""
        page_w, page_h = A4
        margin = 20 * mm
        c = pdf_canvas.Canvas(str(target), pagesize=A4)

        # Header banner
        banner_h = 34 * mm
        c.setFillColor(colors.HexColor("#FCE4EC"))
        c.rect(0, page_h - banner_h, page_w, banner_h, fill=1, stroke=0)

        c.setFillColor(colors.HexColor("#AD1457"))
        c.setFont("Helvetica-Bold", 18)
        c.drawString(margin, page_h - 15 * mm, BUSINESS.receipt_header_name)

        c.setFillColor(colors.HexColor("#2D2A32"))
        c.setFont("Helvetica", 10)
        c.drawString(
            margin,
            page_h - 22 * mm,
            f"{BUSINESS.address_line_1} {BUSINESS.address_line_2}",
        )
        c.drawString(margin, page_h - 27 * mm, f"Contact: {BUSINESS.contact}")

        # Receipt metadata right-aligned
        c.setFont("Helvetica-Bold", 11)
        c.drawRightString(page_w - margin, page_h - 15 * mm, f"Receipt: {sale.bill_number}")
        c.setFont("Helvetica", 10)
        c.drawRightString(
            page_w - margin,
            page_h - 22 * mm,
            sale.created_at.strftime("%Y-%m-%d %I:%M %p"),
        )
        c.drawRightString(
            page_w - margin,
            page_h - 27 * mm,
            f"Payment: {sale.payment_method}",
        )

        # Items table
        y = page_h - 48 * mm
        c.setFillColor(colors.HexColor("#D81B60"))
        c.rect(margin, y - 2 * mm, page_w - 2 * margin, 8 * mm, fill=1, stroke=0)

        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin + 3 * mm, y, "Product")
        c.drawRightString(page_w - margin - 62 * mm, y, "Qty")
        c.drawRightString(page_w - margin - 32 * mm, y, "Price (PKR)")
        c.drawRightString(page_w - margin - 3 * mm, y, "Total (PKR)")

        y -= 9 * mm
        c.setFillColor(colors.HexColor("#2D2A32"))
        c.setFont("Helvetica", 10)

        for idx, item in enumerate(sale.items):
            if y < 55 * mm:
                c.showPage()
                y = page_h - 25 * mm
                c.setFont("Helvetica", 10)

            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#FFF5F8"))
                c.rect(margin, y - 2 * mm, page_w - 2 * margin, 7 * mm, fill=1, stroke=0)
                c.setFillColor(colors.HexColor("#2D2A32"))

            c.drawString(margin + 3 * mm, y, item.product_name[:48])
            c.drawRightString(page_w - margin - 62 * mm, y, str(item.quantity))
            c.drawRightString(page_w - margin - 32 * mm, y, f"{item.unit_price_pkr:,.2f}")
            c.drawRightString(page_w - margin - 3 * mm, y, f"{item.line_total_pkr:,.2f}")
            y -= 7 * mm

        y -= 6 * mm
        c.setStrokeColor(colors.HexColor("#F8BBD0"))
        c.line(margin, y, page_w - margin, y)
        y -= 10 * mm

        summary_x_label = page_w - margin - 75 * mm
        summary_x_val = page_w - margin - 3 * mm

        for label, value, is_bold in (
            ("Subtotal", format_pkr(sale.subtotal_paisa), False),
            ("Discount", format_pkr(sale.discount_paisa), False),
            ("Grand Total", format_pkr(sale.grand_total_paisa), True),
            ("Payment Method", sale.payment_method, False),
            ("Paid Amount", format_pkr(sale.amount_received_paisa), False),
            ("Change", format_pkr(sale.change_return_paisa), False),
        ):
            c.setFont("Helvetica-Bold" if is_bold else "Helvetica", 11 if is_bold else 10)
            c.drawString(summary_x_label, y, label)
            c.drawRightString(summary_x_val, y, value)
            y -= 7 * mm

        y -= 10 * mm
        c.setFillColor(colors.HexColor("#AD1457"))
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(page_w / 2, y, "Thank You For Shopping!")

        c.showPage()
        c.save()

    def build_escpos_bytes(self, sale: Sale, layout: str = "80mm") -> bytes:
        """Build raw ESC/POS command bytes using python-escpos Dummy printer."""
        if Dummy is None:
            raise ReceiptError(
                "ESC/POS thermal printing requires optional package 'python-escpos'."
            )
        printer = Dummy()
        text_receipt = self.format_text_receipt(sale, layout=layout)
        printer.set(align="left")
        printer.text(text_receipt + "\n\n\n")
        printer.cut()
        return printer.output

    def print_escpos(self, sale: Sale, layout: str = "80mm") -> str:
        """
        Send receipt to configured ESC/POS printer (USB, Network, Serial, or File spool).
        Returns a descriptive status message.
        """
        raw_bytes = self.build_escpos_bytes(sale, layout=layout)
        mode = str(ESCPOS_CONFIG.get("mode", "file")).lower()

        if mode == "usb":
            printer = Usb(
                int(ESCPOS_CONFIG["usb_vendor_id"]),
                int(ESCPOS_CONFIG["usb_product_id"]),
            )
            printer._raw(raw_bytes)
            printer.close()
            return "Receipt sent to USB ESC/POS printer."

        if mode == "network":
            printer = Network(
                str(ESCPOS_CONFIG["network_host"]),
                port=int(ESCPOS_CONFIG["network_port"]),
            )
            printer._raw(raw_bytes)
            printer.close()
            return "Receipt sent to network ESC/POS printer."

        if mode == "serial":
            printer = Serial(
                devfile=str(ESCPOS_CONFIG["serial_port"]),
                baudrate=int(ESCPOS_CONFIG["serial_baudrate"]),
            )
            printer._raw(raw_bytes)
            printer.close()
            return "Receipt sent to serial ESC/POS printer."

        # Offline safe spool mode when no physical thermal hardware is attached
        spool_path = Path(str(ESCPOS_CONFIG.get("spool_file", self.output_dir / "last_escpos_print.bin")))
        spool_path.parent.mkdir(parents=True, exist_ok=True)
        printer = EscposFile(str(spool_path))
        printer._raw(raw_bytes)
        printer.close()
        return f"ESC/POS print payload generated ({spool_path.name})."

    @staticmethod
    def open_pdf_with_os(pdf_path: Path) -> None:
        """Open a generated PDF receipt using the operating system's default viewer/printer."""
        if os.name == "nt":
            os.startfile(str(pdf_path))  # type: ignore[attr-defined]
        else:
            import subprocess

            subprocess.Popen(["xdg-open", str(pdf_path)])
