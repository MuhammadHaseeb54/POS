"""Tests for PDF receipt generation (58mm, 80mm, A4), ESC/POS bytes, and product labels."""

from __future__ import annotations

from pathlib import Path

from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.products.label_generator import LabelGenerator
from modules.products.service import ProductInput, ProductService
from modules.receipts.service import ReceiptService


def test_receipt_pdf_layouts_and_escpos_output(
    tmp_path: Path,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Aloe Vera Gel",
            category_id=cat.id,
            sale_price="450",
            quantity=10,
            barcode="ALOE-01",
        )
    )

    cart = BillingCart()
    cart.add_product(product, qty=2)
    sale = billing_service.complete_sale(
        cart=cart,
        payment_method="Cash",
        discount="50",
        amount_received="1000",
    )

    receipt_svc = ReceiptService(output_dir=tmp_path / "receipts")

    for layout in ("58mm", "80mm", "A4"):
        pdf_path = receipt_svc.generate_pdf_receipt(sale, layout=layout)
        assert pdf_path.exists()
        assert pdf_path.stat().st_size > 500
        assert pdf_path.read_bytes().startswith(b"%PDF")

    preview = receipt_svc.format_text_receipt(sale, layout="80mm")
    assert "ANZISH SHOPPING CENTER" in preview
    assert "03377907400" in preview
    assert sale.bill_number in preview
    assert "Thank You For Shopping!" in preview

    escpos_bytes = receipt_svc.build_escpos_bytes(sale, layout="80mm")
    assert b"ANZISH SHOPPING CENTER" in escpos_bytes


def test_qr_and_barcode_label_generation(
    tmp_path: Path,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Shimmer Nail Polish",
            category_id=cat.id,
            sale_price="280",
            quantity=12,
            barcode="690000000999",
            qr_code="ANZ-NP-999",
        )
    )

    gen = LabelGenerator(output_dir=tmp_path / "labels")
    label_png = gen.generate_product_label_image(product)
    label_pdf = gen.generate_product_label_pdf(product)

    assert label_png.exists() and label_png.stat().st_size > 500
    assert label_pdf.exists() and label_pdf.read_bytes().startswith(b"%PDF")
