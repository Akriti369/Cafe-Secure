"""Management command to seed complete demonstration café menu, customizations, and tables."""

from django.core.management.base import BaseCommand
from django.utils.text import slugify

from apps.menu.models import Category, CustomizationGroup, CustomizationOption, MenuItem
from apps.reservations.models import CafeTable


class Command(BaseCommand):
    help = "Seed demonstration menu categories, items, customization options, and café tables."

    def handle(self, *args, **options):
        categories_data = [
            ("Hot Coffee", "Single-origin espresso and velvety steamed milk classics.", 1),
            ("Cold Coffee", "Slow-steeped cold brews and chilled espresso blends.", 2),
            ("Tea & Non-Coffee", "Artisanal teas, matcha, and spiced Indian chai.", 3),
            ("Soft Drinks", "Chilled sodas and bottled water.", 4),
            ("Mocktails & Refreshers", "Botanical coolers and citrus mocktails.", 5),
            ("Shakes & Smoothies", "Thick hand-spun shakes and fresh fruit smoothies.", 6),
            ("Café Food", "Freshly baked pizzas, pastas, sandwiches, and small plates.", 7),
            ("Desserts & Bakery", "Warm bakes, tiramisu, cheesecakes, and artisanal ice cream.", 8),
        ]

        cat_map = {}
        for name, desc, order in categories_data:
            cat, _ = Category.objects.update_or_create(
                slug=slugify(name),
                defaults={"name": name, "description": desc, "display_order": order, "is_active": True},
            )
            cat_map[name] = cat

        # (category, name, price_inr, temp, caffeine, flavor, customizable, featured, special, veg, vegan, gf, img)
        items_data = [
            # Hot Coffee
            ("Hot Coffee", "Espresso", 140, "HOT", True, "CLASSIC", True, False, False, True, True, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Americano", 160, "HOT", True, "CLASSIC", True, False, False, True, True, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Cappuccino", 210, "HOT", True, "CLASSIC", True, True, True, True, False, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Café Latte", 220, "HOT", True, "CLASSIC", True, True, False, True, False, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Flat White", 225, "HOT", True, "CLASSIC", True, False, False, True, False, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Mocha", 250, "HOT", True, "CHOCOLATE", True, True, False, True, False, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Caramel Macchiato", 260, "HOT", True, "CLASSIC", True, False, True, True, False, True, "images/real-hot-coffee.jpg"),
            ("Hot Coffee", "Hot Chocolate", 240, "HOT", False, "CHOCOLATE", True, False, False, True, False, True, "images/real-hot-coffee.jpg"),
            # Cold Coffee
            ("Cold Coffee", "Iced Americano", 180, "COLD", True, "CLASSIC", True, False, False, True, True, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Iced Latte", 240, "COLD", True, "CLASSIC", True, True, False, True, False, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Cold Brew", 230, "COLD", True, "CLASSIC", True, True, True, True, True, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Classic Cold Coffee", 245, "COLD", True, "CLASSIC", True, True, False, True, False, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Hazelnut Cold Coffee", 270, "COLD", True, "CLASSIC", True, False, False, True, False, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Caramel Frappé", 280, "COLD", True, "CLASSIC", True, False, False, True, False, True, "images/real-iced-latte.jpg"),
            ("Cold Coffee", "Chocolate Frappé", 285, "COLD", True, "CHOCOLATE", True, False, False, True, False, True, "images/real-iced-latte.jpg"),
            # Tea & Non-Coffee
            ("Tea & Non-Coffee", "Matcha Latte", 270, "HOT", True, "SPICED", True, True, False, True, False, True, "images/products/tea-matcha.jpg"),
            ("Tea & Non-Coffee", "Masala Chai", 150, "HOT", True, "SPICED", True, True, True, True, False, True, "images/products/tea-matcha.jpg"),
            ("Tea & Non-Coffee", "Green Tea", 140, "HOT", True, "SPICED", False, False, False, True, True, True, "images/products/tea-matcha.jpg"),
            ("Tea & Non-Coffee", "Lemon Iced Tea", 180, "COLD", True, "FRUITY", True, False, False, True, True, True, "images/products/mocktail.jpg"),
            ("Tea & Non-Coffee", "Peach Iced Tea", 190, "COLD", True, "FRUITY", True, False, False, True, True, True, "images/products/mocktail.jpg"),
            # Soft Drinks
            ("Soft Drinks", "Coca-Cola", 90, "COLD", True, "CLASSIC", False, False, False, True, True, True, "images/menu-cold-drinks.jpg"),
            ("Soft Drinks", "Diet Coke", 95, "COLD", True, "CLASSIC", False, True, False, True, True, True, "images/menu-cold-drinks.jpg"),
            ("Soft Drinks", "Coke Zero", 95, "COLD", True, "CLASSIC", False, False, False, True, True, True, "images/menu-cold-drinks.jpg"),
            ("Soft Drinks", "Sprite", 90, "COLD", False, "FRUITY", False, False, False, True, True, True, "images/menu-cold-drinks.jpg"),
            ("Soft Drinks", "Soda", 70, "COLD", False, "CLASSIC", False, False, False, True, True, True, "images/menu-cold-drinks.jpg"),
            ("Soft Drinks", "Bottled Water", 40, "NEUTRAL", False, "CLASSIC", False, False, False, True, True, True, "images/menu-cold-drinks.jpg"),
            # Mocktails & Refreshers
            ("Mocktails & Refreshers", "Virgin Mojito", 210, "COLD", False, "FRUITY", False, True, False, True, True, True, "images/products/mocktail.jpg"),
            ("Mocktails & Refreshers", "Blue Lagoon", 220, "COLD", False, "FRUITY", False, False, False, True, True, True, "images/products/mocktail.jpg"),
            ("Mocktails & Refreshers", "Watermelon Cooler", 215, "COLD", False, "FRUITY", False, False, False, True, True, True, "images/products/mocktail.jpg"),
            ("Mocktails & Refreshers", "Strawberry Cooler", 225, "COLD", False, "FRUITY", False, False, False, True, True, True, "images/products/mocktail.jpg"),
            ("Mocktails & Refreshers", "Lemon Mint Cooler", 195, "COLD", False, "FRUITY", False, False, False, True, True, True, "images/products/mocktail.jpg"),
            # Shakes & Smoothies
            ("Shakes & Smoothies", "Chocolate Shake", 250, "COLD", False, "CHOCOLATE", True, False, False, True, False, True, "images/products/shake.jpg"),
            ("Shakes & Smoothies", "Oreo Shake", 265, "COLD", False, "CHOCOLATE", True, False, False, True, False, False, "images/products/shake.jpg"),
            ("Shakes & Smoothies", "Strawberry Shake", 255, "COLD", False, "FRUITY", True, False, False, True, False, True, "images/products/shake.jpg"),
            ("Shakes & Smoothies", "Vanilla Shake", 235, "COLD", False, "CLASSIC", True, False, False, True, False, True, "images/products/shake.jpg"),
            ("Shakes & Smoothies", "Mango Smoothie", 260, "COLD", False, "FRUITY", False, False, False, True, False, True, "images/products/shake.jpg"),
            ("Shakes & Smoothies", "Banana Smoothie", 240, "COLD", False, "FRUITY", False, False, False, True, False, True, "images/products/shake.jpg"),
            # Café Food
            ("Café Food", "Margherita Pizza", 360, "HOT", False, "SAVORY", False, True, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Farmhouse Pizza", 420, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Pasta Alfredo", 340, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Arrabbiata Pasta", 330, "HOT", False, "SAVORY", False, False, False, True, True, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Veg Burger", 240, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Paneer Burger", 275, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Grilled Sandwich", 220, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Club Sandwich", 260, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Garlic Bread", 180, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "French Fries", 160, "HOT", False, "SAVORY", False, False, False, True, True, True, "images/products/pizza-food.jpg"),
            ("Café Food", "Peri Peri Fries", 185, "HOT", False, "SAVORY", False, False, False, True, True, True, "images/products/pizza-food.jpg"),
            ("Café Food", "Nachos", 230, "NEUTRAL", False, "SAVORY", False, False, False, True, False, True, "images/products/pizza-food.jpg"),
            ("Café Food", "Wraps", 250, "HOT", False, "SAVORY", False, False, False, True, False, False, "images/products/pizza-food.jpg"),
            ("Café Food", "Momos", 210, "HOT", False, "SAVORY", False, False, False, True, True, False, "images/products/pizza-food.jpg"),
            # Desserts & Bakery
            ("Desserts & Bakery", "Chocolate Brownie", 190, "HOT", False, "CHOCOLATE", False, True, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Cheesecake", 280, "COLD", False, "CLASSIC", False, False, True, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Tiramisu", 310, "COLD", True, "CHOCOLATE", False, True, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Croissant", 170, "HOT", False, "CLASSIC", False, False, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Chocolate Muffin", 160, "NEUTRAL", False, "CHOCOLATE", False, False, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Waffles", 270, "HOT", False, "CLASSIC", False, False, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Cookies", 120, "NEUTRAL", False, "CHOCOLATE", False, False, False, True, False, False, "images/products/dessert-tiramisu.jpg"),
            ("Desserts & Bakery", "Ice Cream", 150, "COLD", False, "CLASSIC", False, False, False, True, False, True, "images/products/dessert-tiramisu.jpg"),
        ]

        for idx, (cat_name, name, price_inr, temp, caff, flavor, custom, feat, spec, veg, vegan, gf, img) in enumerate(items_data, start=1):
            MenuItem.objects.update_or_create(
                slug=slugify(name),
                defaults={
                    "category": cat_map[cat_name],
                    "name": name,
                    "description": f"Crafted fresh to order at {cat_name.lower()} bar — demonstration café menu item.",
                    "price_paise": price_inr * 100,
                    "temperature": temp,
                    "has_caffeine": caff,
                    "flavor_profile": flavor,
                    "is_customizable": custom,
                    "is_featured": feat,
                    "is_todays_special": spec,
                    "is_vegetarian": veg,
                    "is_vegan": vegan,
                    "is_gluten_free": gf,
                    "is_available": True,
                    "ingredients_demo": "Demonstration ingredient listing (editable by staff).",
                    "allergens_demo": "Demonstration allergen notice: may contain dairy, gluten, or nuts (editable).",
                    "image_path": img,
                    "display_order": idx,
                },
            )

        # Customization Groups & Options
        groups_data = [
            ("Size", "SINGLE", False, 1, [("Regular (240ml)", 0), ("Large (350ml)", 4000)]),
            ("Milk Preference", "SINGLE", False, 2, [("Whole Milk", 0), ("Skim Milk", 0), ("Oat Milk", 5000), ("Almond Milk", 5000)]),
            ("Sweetness", "SINGLE", False, 3, [("No Sugar", 0), ("Less Sweet", 0), ("Regular", 0), ("Extra Sweet", 0)]),
            ("Ice Level", "SINGLE", False, 4, [("No Ice", 0), ("Light Ice", 0), ("Regular Ice", 0)]),
            ("Add-ons", "MULTIPLE", False, 5, [("Extra Espresso Shot", 5500), ("Vanilla Syrup", 3500), ("Hazelnut Syrup", 3500), ("Caramel Drizzle", 3500), ("Whipped Cream", 4000)]),
        ]

        for g_name, sel_type, req, order, opts in groups_data:
            grp, _ = CustomizationGroup.objects.update_or_create(
                slug=slugify(g_name),
                defaults={"name": g_name, "selection_type": sel_type, "is_required": req, "display_order": order},
            )
            for o_idx, (o_name, delta) in enumerate(opts, start=1):
                CustomizationOption.objects.update_or_create(
                    group=grp,
                    name=o_name,
                    defaults={"price_delta_paise": delta, "is_available": True, "display_order": o_idx},
                )

        # Café Tables
        tables_data = [
            ("T1", 2, CafeTable.SeatingZone.WINDOW),
            ("T2", 2, CafeTable.SeatingZone.WINDOW),
            ("T3", 4, CafeTable.SeatingZone.INDOOR),
            ("T4", 4, CafeTable.SeatingZone.INDOOR),
            ("T5", 6, CafeTable.SeatingZone.LOUNGE),
            ("T6", 4, CafeTable.SeatingZone.PATIO),
            ("T7", 8, CafeTable.SeatingZone.LOUNGE),
            ("T8", 10, CafeTable.SeatingZone.PATIO),
        ]
        for num, cap, zone in tables_data:
            CafeTable.objects.update_or_create(
                table_number=num,
                defaults={"capacity": cap, "seating_zone": zone, "is_active": True},
            )

        self.stdout.write(self.style.SUCCESS("Seeded कॉफी menu, customizations, and tables successfully."))
