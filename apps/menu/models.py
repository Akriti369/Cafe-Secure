"""Menu, category, and server-authoritative customization models."""

from decimal import Decimal

from django.db import models


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name_plural = "Categories"

    def __str__(self) -> str:
        return self.name


class MenuItem(models.Model):
    class Temperature(models.TextChoices):
        HOT = "HOT", "Hot"
        COLD = "COLD", "Cold"
        NEUTRAL = "NEUTRAL", "Room / Neutral"

    class FlavorProfile(models.TextChoices):
        CLASSIC = "CLASSIC", "Classic"
        CHOCOLATE = "CHOCOLATE", "Chocolate"
        FRUITY = "FRUITY", "Fruity"
        SPICED = "SPICED", "Spiced / Herbal"
        SAVORY = "SAVORY", "Savory"

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="items")
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    description = models.TextField(blank=True)
    price_paise = models.PositiveIntegerField(help_text="Authoritative price in integer paise (INR * 100)")

    is_vegetarian = models.BooleanField(default=True)
    is_vegan = models.BooleanField(default=False)
    is_gluten_free = models.BooleanField(default=False)
    is_available = models.BooleanField(default=True, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_todays_special = models.BooleanField(default=False, db_index=True)
    is_customizable = models.BooleanField(default=False)

    temperature = models.CharField(max_length=16, choices=Temperature.choices, default=Temperature.NEUTRAL)
    has_caffeine = models.BooleanField(default=False)
    flavor_profile = models.CharField(
        max_length=16,
        choices=FlavorProfile.choices,
        default=FlavorProfile.CLASSIC,
    )

    ingredients_demo = models.TextField(
        blank=True,
        help_text="Demonstration ingredient information (editable by staff).",
    )
    allergens_demo = models.CharField(
        max_length=255,
        blank=True,
        help_text="Demonstration allergen notice (editable by staff).",
    )
    image_path = models.CharField(max_length=255, default="images/menu-placeholder.svg")
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price_paise__gte=100),
                name="menuitem_price_gte_100_paise",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} (₹{self.price_rupees:.0f})"

    @property
    def price_rupees(self) -> Decimal:
        return (Decimal(self.price_paise) / Decimal("100")).quantize(Decimal("0.01"))


class CustomizationGroup(models.Model):
    class SelectionType(models.TextChoices):
        SINGLE = "SINGLE", "Single Choice"
        MULTIPLE = "MULTIPLE", "Multiple Choice"

    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)
    selection_type = models.CharField(max_length=16, choices=SelectionType.choices, default=SelectionType.SINGLE)
    is_required = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self) -> str:
        return self.name


class CustomizationOption(models.Model):
    group = models.ForeignKey(CustomizationGroup, on_delete=models.CASCADE, related_name="options")
    name = models.CharField(max_length=80)
    price_delta_paise = models.PositiveIntegerField(default=0)
    is_available = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "name"]
        unique_together = [("group", "name")]

    def __str__(self) -> str:
        if self.price_delta_paise:
            return f"{self.name} (+₹{self.price_delta_paise / 100:.0f})"
        return self.name

    @property
    def price_delta_rupees(self) -> Decimal:
        return (Decimal(self.price_delta_paise) / Decimal("100")).quantize(Decimal("0.01"))
