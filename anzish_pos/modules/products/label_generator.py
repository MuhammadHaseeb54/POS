"""QR code, Barcode, and printable label generation for products."""

from __future__ import annotations

from pathlib import Path

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont
import qrcode
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas

from config.settings import BUSINESS, LABELS_DIR, ensure_directories
from database.models import Product
from utils.money import format_pkr


class LabelGenerator:
    """Generates QR code images, Code128 barcode images, and printable labels."""

    def __init__(self, output_dir: Path | None = None) -> None:
        ensure_directories()
        self.output_dir = output_dir or LABELS_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_filename(text: str) -> str:
        return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in text)

    def generate_qr_image(self, data: str, filename_stem: str | None = None) -> Path:
        """Generate a crisp PNG QR code image and return its saved file path."""
        if not data or not data.strip():
            raise ValueError("QR code data cannot be empty.")
        stem = self._safe_filename(filename_stem or data)
        out_path = self.output_dir / f"{stem}_qr.png"

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=2,
        )
        qr.add_data(data.strip())
        qr.make(fit=True)
        img = qr.make_image(fill_color="#2D2A32", back_color="white").convert("RGB")
        img.save(out_path, format="PNG")
        return out_path

    def generate_barcode_image(
        self, data: str, filename_stem: str | None = None
    ) -> Path:
        """Generate a Code128 PNG barcode image and return its saved file path."""
        if not data or not data.strip():
            raise ValueError("Barcode data cannot be empty.")
        stem = self._safe_filename(filename_stem or data)
        out_base = self.output_dir / f"{stem}_barcode"

        code128_cls = barcode.get_barcode_class("code128")
        writer = ImageWriter()
        code_obj = code128_cls(data.strip(), writer=writer)
        saved_path = Path(
            code_obj.save(
                str(out_base),
                options={
                    "module_width": 0.35,
                    "module_height": 12.0,
                    "quiet_zone": 3.0,
                    "font_size": 9,
                    "text_distance": 3.5,
                    "background": "white",
                    "foreground": "#2D2A32",
                },
            )
        )
        return saved_path

    def generate_product_label_image(self, product: Product) -> Path:
        """Compose a printable sticker image containing shop name, price, barcode & QR."""
        barcode_value = product.barcode or product.product_code
        qr_value = product.qr_code or product.product_code

        barcode_path = self.generate_barcode_image(
            barcode_value, f"{product.product_code}_bc"
        )
        qr_path = self.generate_qr_image(qr_value, f"{product.product_code}_qr")

        label_w, label_h = 560, 260
        card = Image.new("RGB", (label_w, label_h), "white")
        draw = ImageDraw.Draw(card)

        # Subtle pink border accent
        draw.rectangle([(4, 4), (label_w - 5, label_h - 5)], outline="#D81B60", width=2)
        draw.rectangle([(4, 4), (label_w - 5, 42)], fill="#FCE4EC")

        font_title = ImageFont.load_default()
        draw.text((16, 16), BUSINESS.receipt_header_name, fill="#AD1457", font=font_title)

        product_title = product.name[:34] + ("..." if len(product.name) > 34 else "")
        draw.text((16, 54), product_title, fill="#2D2A32", font=font_title)
        draw.text(
            (16, 74),
            f"Code: {product.product_code}   |   Price: {format_pkr(product.sale_price_paisa)}",
            fill="#4A4453",
            font=font_title,
        )

        bc_img = Image.open(barcode_path).convert("RGB")
        bc_img.thumbnail((340, 140))
        card.paste(bc_img, (16, 102))

        qr_img = Image.open(qr_path).convert("RGB")
        qr_img.thumbnail((155, 155))
        card.paste(qr_img, (385, 86))

        out_path = self.output_dir / f"{self._safe_filename(product.product_code)}_label.png"
        card.save(out_path, format="PNG")
        return out_path

    def generate_product_label_pdf(self, product: Product) -> Path:
        """Create a ready-to-print PDF label (75mm x 38mm) for thermal/sticker printers."""
        label_img_path = self.generate_product_label_image(product)
        out_pdf = self.output_dir / f"{self._safe_filename(product.product_code)}_label.pdf"

        width_pt = 75 * mm
        height_pt = 38 * mm
        c = pdf_canvas.Canvas(str(out_pdf), pagesize=(width_pt, height_pt))
        c.drawImage(
            str(label_img_path),
            1.5 * mm,
            1.5 * mm,
            width=72 * mm,
            height=35 * mm,
            preserveAspectRatio=True,
        )
        c.showPage()
        c.save()
        return out_pdf
