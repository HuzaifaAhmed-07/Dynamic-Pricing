import pandas as pd
import pytest

from pricing.scrape.match import (
    choose_links,
    drop_price_gaps,
    guess_category,
    match_score,
    matched_table,
    pick_for_checking,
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

SAME += [
    (
        "usb_drives",
        "SanDisk Ultra Dual SDDDC3-064G-G46 Flash Drive, with USB Type-C",
        "SanDisk 64GB Ultra Dual Drive Go USB Type-C Flash Drive, Black",
    ),
    ("headsets", "ASUS TUF H1 Gen II Headset", "ASUS TUF Gaming H1 2nd Gen Wired Headset"),
    ("headsets", "AULA A700 RGB Wireless Headset", "AULA A700 Wireless Headset"),
    ("mouse_pads", "Logitech G640 Large Mouse Pad", "Logitech G640 Mouse Pad"),
]

DIFFERENT = [
    ("mice", "HyperX Pulsefire Haste 2 Mouse", "HyperX Pulsefire Haste 2 Core Mouse"),
    ("mice", "HyperX Pulsefire Haste 2 Core Mouse", "HyperX Pulsefire Haste 2 Pro Mouse"),
    ("mice", "Glorious Model O Mouse", "Glorious Model D Mouse"),
    ("mice", "Attack Shark X11 Mouse", "Attack Shark X11 Ultra Mouse"),
    ("mice", "Corsair Harpoon RGB Wired Mouse", "Corsair Harpoon RGB Wireless Mouse"),
    ("mice", "Glorious Model D RGB Gaming Mouse", "Glorious Model D Wireless Gaming Mouse"),
    ("mouse_pads", "SteelSeries QcK Performance L Mouse Pad", "SteelSeries QcK Performance M Pad"),
    ("mouse_pads", "SteelSeries QcK Medium Mouse Pad", "SteelSeries QcK Mouse Pad"),
    ("mouse_pads", "SteelSeries QcK Pad – Medium", "SteelSeries QcK Pad – Medium RGB Prism"),
    ("ram", "Kingston FURY Beast Non-RGB 16GB 5600MHz", "Kingston FURY Beast RGB 16GB 5600MHz"),
    ("ram", "Lexar THOR 32GB 6000MHz DDR5", "Lexar THOR 2nd Gen 32GB 6000MHz DDR5"),
    ("keyboards", "Glorious GMMK Full Size Keyboard", "Glorious GMMK Compact Keyboard"),
    ("controllers", "GameSir G7 Pro Wired Controller", "GameSir G7 Pro Wireless Controller"),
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


def test_one_store_listing_two_versions_keeps_them_apart():
    data = listings(
        ("techarc", "Redragon H120 Wired Mouse", 3000),
        ("techarc", "Redragon H120 RGB Wired Mouse", 4000),
        ("techmatched", "Redragon H120 RGB Wired Mouse", 4100),
    )
    table = matched_table(data).sort_values("techarc_price")
    assert table["n_stores"].tolist() == [1, 2]
    assert table["techarc_price"].tolist() == [3000, 4000]
    assert table["price_ratio"].tolist() == [1.0, 1.02]


def test_a_listing_that_fits_two_models_is_not_guessed():
    data = listings(
        ("techmatched", "Aula S75 Mouse", 14000),  # does not say which
        ("techarc", "Aula S75 Wired Mouse", 7000),
        ("techarc", "Aula S75 Wireless Mouse", 12000),
    )
    assert matched_table(data)["n_stores"].tolist() == [1, 1, 1]
    assert matched_table(data.iloc[[0, 2]])["n_stores"].tolist() == [2]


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


def test_check_list_has_the_largest_gaps_and_every_category():
    table = pd.DataFrame(
        {
            "model_id": range(30),
            "category": ["mice", "ram", "fans"] * 10,
            "n_stores": [2] * 28 + [1, 1],
            "price_ratio": [1 + n / 100 for n in range(30)],
        }
    )
    check = pick_for_checking(table, 10, seed=42)
    assert check["picked"].tolist() == ["largest price gap"] * 2 + ["random"] * 8
    assert check["model_id"].head(2).tolist() == [27, 26]  # 28 and 29 are in one store only
    assert check["model_id"].is_unique
    assert set(check["category"].tail(8)) == {"mice", "ram", "fans"}


def test_models_above_the_price_limit_are_dropped():
    data = listings(
        ("techarc", "Razer Cobra Mouse", 170),  # exactly 1.7 times: stays
        ("techmatched", "Razer Cobra Mouse", 100),
        ("techarc", "Razer Basilisk V3 Mouse", 1701),  # just above: goes
        ("techmatched", "Razer Basilisk V3 Mouse", 1000),
        ("techarc", "Razer Viper V3 Mouse", 50),  # one store: nothing to compare
    )
    kept, dropped = drop_price_gaps(matched_table(data), 1.7)
    assert sorted(kept["model"]) == ["Razer Cobra Mouse", "Razer Viper V3 Mouse"]
    assert dropped["model"].tolist() == ["Razer Basilisk V3 Mouse"]


def test_products_that_are_not_new_are_skipped():
    names = ["Used", "Open Box", "Box Open", "Refurbished"]
    data = listings(
        *[("techarc", f"Razer Cobra Mouse – {name}", 50) for name in names],
        ("techarc", "Razer Cobra Mouse", 100),
        ("techarc", "Razer Viper V3 Mouse", 60),
    )
    data.loc[5, "category"] = "Used Items"  # the title does not say it, the category does
    table = matched_table(data)
    assert table[["model", "techarc_price", "listings"]].values.tolist() == [
        ["Razer Cobra Mouse", 100, 1]
    ]


def test_a_match_marked_wrong_by_hand_is_separated():
    data = listings(
        ("techarc", "Razer Cobra Mouse – Black", 150),
        ("techarc", "Razer Cobra Mouse – White", 140),
        ("techmatched", "Razer Cobra Mouse", 100),
    )
    wrong = {"Razer Cobra Mouse – Black", "Razer Cobra Mouse"}  # links equal names here
    table = matched_table(data, [wrong])
    assert table["n_stores"].tolist() == [1, 1]
    assert sorted(table["listings"]) == [1, 2]
