import pandas as pd
import pytest

from pricing.scrape.match import (
    choose_links,
    guess_category,
    match_score,
    matched_table,
    read_name,
)


def score(category, a, b):
    keys = read_name(a, category), read_name(b, category)
    assert None not in keys
    assert match_score(*keys) == match_score(*reversed(keys))
    return match_score(*keys)


SAME = [
    ("mice", "Attack Shark X11 Wireless Gaming Mouse – White", "ATTACK SHARK X11 Mouse – Black"),
    ("mice", "HyperX Pulsefire Haste 2 Wired Gaming Mouse", "hyperx pulsefire haste 2 mouse white"),
    ("mice", "ATK A9 2.0 Mouse", "ATK A9 2 Mouse"),
    ("headsets", "ATTACK SHARK L50PRO Gaming Headset", "Attack Shark L50 Pro Wireless Headset"),
    ("headsets", "Attack Shark L60 Ultra-Light Headset", "Attack Shark L60 Headset"),
    ("keyboards", "Aula Leobog AMG65 Keyboard", "LEOBOG AMG65 Mechanical Keyboard, V3 Switch"),
    (
        "ram",
        "XPG Lancer Blade RGB 32GB (2x16GB) 6000MHz C36 DRAM Memory",
        "xpg lancer blade rgb 32gb 2x16gb 6000mhz c36 ddr5 ram black",
    ),
    (
        "usb_drives",
        "SanDisk Ultra Flair SDCZ73-064G-G46 Flash Drive, Up to 150MB/s",
        "sandisk 64gb ultra flair usb flash drive",
    ),
    ("fans", "Thermalright TL-M12QR-S X3 120mm 3 Pack Fan", "thermalright tl m12qr s x3 case fan"),
]

DIFFERENT = [
    ("mice", "HyperX Pulsefire Haste 2 Mouse", "HyperX Pulsefire Haste 2 Core Mouse"),
    ("mice", "HyperX Pulsefire Haste 2 Core Mouse", "HyperX Pulsefire Haste 2 Pro Mouse"),
    ("mice", "Glorious Model O Mouse", "Glorious Model D Mouse"),
    ("mice", "Attack Shark X11 Mouse", "Attack Shark X11 Ultra Mouse"),
    ("mice", "Corsair Harpoon RGB Wired Mouse", "Corsair Harpoon RGB Wireless Mouse"),
    ("mice", "Glorious Model D RGB Gaming Mouse", "Glorious Model D Wireless Gaming Mouse"),
    ("mice", "ATK A9 Plus Mouse", "ATK A9+ Pro Mouse"),
    ("keyboards", "Aula F75 Keyboard", "Aula F75 Max Keyboard"),
    ("keyboards", "Aula F75 Keyboard", "Redragon F75 Keyboard"),
    ("mouse_pads", "ATK X83 Mouse Pad, 450x400x4mm", "ATK X83 Mouse Pad, 900x400x4mm"),
    ("ram", "Transcend JetRam 16GB 3200MHz DDR4", "Transcend JetRam 8GB 3200MHz DDR4"),
    ("ram", "Lexar THOR 32GB 6000MHz DDR5", "Lexar THOR 32GB 6400MHz DDR5"),
    ("ram", "Transcend 16GB 5600MHz DDR5 Laptop RAM", "Transcend 16GB 5600MHz DDR5 Desktop RAM"),
    ("ram", "Corsair Vengeance RGB 32GB 6000MHz", "Corsair Vengeance 32GB 6000MHz"),
    ("usb_drives", "SanDisk Ultra Flair 64GB USB 3.0", "SanDisk Ultra Flair 128GB USB 3.0"),
    ("controllers", "GameSir G7 Pro 8K PC Controller", "GameSir G7 Pro Controller"),
    ("usb_drives", "SanDisk Ultra Dual SDDDC3-064G-G46", "SanDisk Ultra Dual SDDDC4-064G-G46"),
    ("fans", "ID-Cooling AS-120 Trio Case Fan", "ID-Cooling AS-120 Single Case Fan"),
]


@pytest.mark.parametrize(("category", "a", "b"), SAME)
def test_same_model(category, a, b):
    assert score(category, a, b) > 0


@pytest.mark.parametrize(("category", "a", "b"), DIFFERENT)
def test_different_models_are_never_mixed(category, a, b):
    assert score(category, a, b) == 0


def test_a_missing_capacity_is_never_guessed():
    assert score("ram", "Lexar 3200MHz DDR4 Memory", "Lexar 16GB 3200MHz DDR4 Memory") == 0


@pytest.mark.parametrize(
    ("category", "name"),
    [
        ("headsets", "HyperX Cloud III (Box Open) Gaming Headset"),
        ("ram", "MSI PRO Z890-A WIFI DDR5 Motherboard – Used"),
        ("keyboards", "Attack Shark C01 Pro Coiled USB-C Keyboard Cable"),
        ("keyboards", "A4tech FG1010S Fstyler Wireless Combo Set"),
        ("mice", "Unknown Brand X1 Mouse"),
    ],
)
def test_unsuitable_or_unclear_listings_are_left_out(category, name):
    assert read_name(name, category) is None


def listings(*rows):
    data = pd.DataFrame(rows, columns=["store", "name", "price"])
    return data.assign(category="mice", condition="new", url=data["name"])


def test_colours_become_one_model_at_the_lowest_price():
    data = listings(
        ("techarc", "Razer Viper V3 Pro Wireless Mouse – Black", 120),
        ("techarc", "Razer Viper V3 Pro Wireless Mouse – White", 110),
        ("techmatched", "Razer Viper V3 Pro Wireless Gaming Mouse", 100),
        ("techmatched", "Razer Viper V3 Hyperspeed Mouse", 60),
    )
    table = matched_table(data)
    assert table["n_stores"].tolist() == [2, 1]
    both = table.iloc[0]
    assert (both["techarc_price"], both["techmatched_price"], both["listings"]) == (110, 100, 3)
    assert both["techarc_name"].endswith("White")
    # Each colour keeps its own price in the listings.
    assert data["price"].tolist() == [120, 110, 100, 60]
    assert pd.isna(table.iloc[1]["techarc_price"])


def test_categories_from_names():
    names = {
        "bloody bp 45w gaming mouse pad": "mouse_pads",
        "sandisk 64gb ultra flair usb flash drive": "usb_drives",
        "corsair rs120 argb 120mm pwm fan single pack": "fans",
        "gamesir g7 pro wireless controller": "controllers",
        "tp link 24 port switch": None,
    }
    assert {name: guess_category(name) for name in names} == names


def test_links_favour_models_in_more_stores_and_respect_the_limit():
    models = pd.DataFrame(
        {
            "model_id": [0, 1, 2],
            "category": "mice",
            "n_stores": [2, 1, 1],
            "name": ["Razer Viper V3 Mouse", "Razer Cobra Mouse", "Razer Basilisk V3 Mouse"],
        }
    )
    links = {
        "a": "razer viper v3 mouse",
        "b": "razer cobra mouse black",
        "c": "razer cobra mouse white",
        "d": "razer basilisk v3 mouse",
        "e": "razer basilisk v3 pro mouse",
    }
    assert choose_links(models, links, 10) == ["a", "b", "d", "c"]
    assert choose_links(models, links, 2) == ["a", "b"]
