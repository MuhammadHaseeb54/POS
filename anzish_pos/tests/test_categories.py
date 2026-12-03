"""Tests for category seeding, creation, duplicate prevention, and reassignment."""

from __future__ import annotations

import pytest

from config.settings import DEFAULT_CATEGORIES
from modules.categories.service import CategoryError, CategoryService
from modules.products.service import ProductInput, ProductService


def test_default_categories_seeded_safely(category_service: CategoryService) -> None:
    categories = category_service.list_categories()
    names = {c.name for c in categories}
    assert len(categories) == len(DEFAULT_CATEGORIES)
    for default_name in DEFAULT_CATEGORIES:
        assert default_name in names


def test_category_creation_and_duplicate_prevention(
    category_service: CategoryService,
) -> None:
    created = category_service.create_category("Hair Serums", "Cosmetic hair care")
    assert created.id is not None
    assert created.name == "Hair Serums"

    # Case-insensitive duplicate prevention
    with pytest.raises(CategoryError, match="already exists"):
        category_service.create_category("hair serums")


def test_category_delete_requires_reassignment_when_in_use(
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cats = category_service.list_categories()
    cat_a = cats[0]
    cat_b = cats[1]

    product = product_service.create_product(
        ProductInput(
            name="Vitamin C Face Wash",
            category_id=cat_a.id,
            purchase_price="300",
            sale_price="450",
            quantity=10,
        )
    )

    with pytest.raises(CategoryError, match="Reassign those products"):
        category_service.delete_category(cat_a.id)

    # Reassign and delete cleanly
    category_service.delete_category(cat_a.id, reassign_to_id=cat_b.id)
    updated_product = product_service.get_product(product.id)
    assert updated_product.category_id == cat_b.id
