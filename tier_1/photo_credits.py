"""
Photographs from Wikimedia Commons, each the one a Wikipedia article uses to show the dish,
chosen by eye and checked to load. All are under free licences (CC BY, CC BY-SA, CC0 or public
domain); the CC licences ask for the author, the licence and a link, which the app shows
beside the photo (`photo_credit`). Unsplash photos need no credit and have none here.
"""

COMMONS = {
    "tikka": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/c/c3/Chicken-Tikkasm.jpg",
        "author": "Atkumar4321",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Chicken-Tikkasm.jpg",
    },
    "chapli": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/33/Chapli_Kebab.jpg/960px-Chapli_Kebab.jpg",
        "author": "Murcotipton",
        "licence": "CC BY-SA 3.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/3.0",
        "page": "https://commons.wikimedia.org/wiki/File:Chapli_Kebab.jpg",
    },
    "naan": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4e/Annapurna_Naan.jpg/960px-Annapurna_Naan.jpg",
        "author": "snowpea&bokchoi",
        "licence": "CC BY 2.0",
        "licence_url": "https://creativecommons.org/licenses/by/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Annapurna_Naan.jpg",
    },
    "chai": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/8/89/Chai_In_Sakora.jpg",
        "author": "Dadhichbittu007",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Chai_In_Sakora.jpg",
    },
    "lassi": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a2/Fatfreelassi.jpg/960px-Fatfreelassi.jpg",
        "author": "Swami Stream",
        "licence": "CC BY 2.0",
        "licence_url": "https://creativecommons.org/licenses/by/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Fatfreelassi.jpg",
    },
    "fried_prawns": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/2/29/Ebi_Fry_003.jpg/960px-Ebi_Fry_003.jpg",
        "author": "Ocdp",
        "licence": "CC0",
        "licence_url": "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
        "page": "https://commons.wikimedia.org/wiki/File:Ebi_Fry_003.jpg",
    },
    "fish_and_chips": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/5/55/Fish%2C_chips_and_mushy_peas.jpg/960px-Fish%2C_chips_and_mushy_peas.jpg",
        "author": "Charles Haynes from Bangalore, India",
        "licence": "CC BY-SA 2.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Fish,_chips_and_mushy_peas.jpg",
    },
    "plain_rice": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f9/Bap_%28cooked_rice%29_2.jpg/960px-Bap_%28cooked_rice%29_2.jpg",
        "author": "plusstory1",
        "licence": "CC BY 4.0",
        "licence_url": "https://creativecommons.org/licenses/by/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Bap_(cooked_rice)_2.jpg",
    },
    "orange_juice": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/0/05/Orangejuice.jpg/960px-Orangejuice.jpg",
        "author": "rawpixel.com",
        "licence": "CC0",
        "licence_url": "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
        "page": "https://commons.wikimedia.org/wiki/File:Orangejuice.jpg",
    },
    "mint_lemonade": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b7/Lemon_%26_Mint.jpg/960px-Lemon_%26_Mint.jpg",
        "author": "Mervat",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Lemon_%26_Mint.jpg",
    },
    "raita": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/7/78/Cucumber-raita.jpg/960px-Cucumber-raita.jpg",
        "author": "Sonia Goyal",
        "licence": "CC BY-SA 2.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Cucumber-raita.jpg",
    },
    "gajar_halwa": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/c/cb/Cuisine_%28268%29_44.jpg",
        "author": "AmanAgrahari01",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Cuisine_(268)_44.jpg",
    },
    "gulab_jamun": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/c/c1/Gulab-jamun-wallpaper-1.jpg",
        "author": "Sapra5379",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Gulab-jamun-wallpaper-1.jpg",
    },
    "kheer": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/46/Kheer.jpg/960px-Kheer.jpg",
        "author": "stu spivack",
        "licence": "CC BY-SA 2.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Kheer.jpg",
    },
    "pakora": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/2/20/19th_June_2015_Pakora.jpg/960px-19th_June_2015_Pakora.jpg",
        "author": "Murcotipton",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:19th_June_2015_Pakora.jpg",
    },
    "haleem": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/2/26/Haleem.JPG/960px-Haleem.JPG",
        "author": "Miansari66",
        "licence": "Public domain",
        "licence_url": "",
        "page": "https://commons.wikimedia.org/wiki/File:Haleem.JPG",
    },
    "mantu": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/c/ca/Kayseride_bir_restoranda_Kayseri_mant%C4%B1s%C4%B1_%28cropped%29.jpg/960px-Kayseride_bir_restoranda_Kayseri_mant%C4%B1s%C4%B1_%28cropped%29.jpg",
        "author": "Kızılkum",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Kayseride_bir_restoranda_Kayseri_mant%C4%B1s%C4%B1_(cropped).jpg",
    },
    "spring_roll": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f2/HK_KTD_%E4%B9%9D%E9%BE%8D%E7%81%A3_Kln_Bay_KITEC_%E4%B9%9D%E9%BE%8D%E7%81%A3%E5%9C%8B%E9%9A%9B%E5%B1%95%E8%B2%BF%E4%B8%AD%E5%BF%83_EMax_Shopping_mall_shop_%E6%96%B0%E6%BD%AE%E6%A8%93%E9%85%92%E5%AE%B6_Crown_Sky_Chinese_Restaurant_food_%E6%98%A5%E5%8D%B7_oil_fried_spring_rolls_May_2023_Px3_02.jpg/960px-thumbnail.jpg",
        "author": "Fenalannm 223",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:HK_KTD_%E4%B9%9D%E9%BE%8D%E7%81%A3_Kln_Bay_KITEC_%E4%B9%9D%E9%BE%8D%E7%81%A3%E5%9C%8B%E9%9A%9B%E5%B1%95%E8%B2%BF%E4%B8%AD%E5%BF%83_EMax_Shopping_mall_shop_%E6%96%B0%E6%BD%AE%E6%A8%93%E9%85%92%E5%AE%B6_Crown_Sky_Chinese_Restaurant_food_%E6%98%A5%E5%8D%B7_oil_fried_spring_rolls_May_2023_Px3_02.jpg",
    },
    "fried_chicken": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2c/Fried-Chicken-Set.jpg/960px-Fried-Chicken-Set.jpg",
        "author": "Evan-Amos",
        "licence": "CC0",
        "licence_url": "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
        "page": "https://commons.wikimedia.org/wiki/File:Fried-Chicken-Set.jpg",
    },
    "nuggets": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d0/McDonalds-Chicken-McNuggets.jpg/960px-McDonalds-Chicken-McNuggets.jpg",
        "author": "Evan-Amos",
        "licence": "Public domain",
        "licence_url": "",
        "page": "https://commons.wikimedia.org/wiki/File:McDonalds-Chicken-McNuggets.jpg",
    },
    "falafel": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/5/57/Falafels_2.jpg/960px-Falafels_2.jpg",
        "author": "Popo le Chien",
        "licence": "CC BY-SA 3.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/3.0",
        "page": "https://commons.wikimedia.org/wiki/File:Falafels_2.jpg",
    },
    "kunafa": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/c/c8/K%C3%BCnefe.jpg",
        "author": "elif ayse",
        "licence": "CC BY 2.0",
        "licence_url": "https://creativecommons.org/licenses/by/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:K%C3%BCnefe.jpg",
    },
    "baklava": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/c/c7/Baklava%281%29.png",
        "author": "Sakaman",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0",
        "page": "https://commons.wikimedia.org/wiki/File:Baklava(1).png",
    },
    "cheesecake": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ea/Baked_cheesecake_with_raspberries_and_blueberries.jpg/960px-Baked_cheesecake_with_raspberries_and_blueberries.jpg",
        "author": "zingyyellow",
        "licence": "CC BY 2.0",
        "licence_url": "https://creativecommons.org/licenses/by/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Baked_cheesecake_with_raspberries_and_blueberries.jpg",
    },
    "daal": {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/2/20/Dal_Tadka_01_%2836779549481%29.jpg/960px-Dal_Tadka_01_%2836779549481%29.jpg",
        "author": "Bharat Mirchandani from Mumbai, India",
        "licence": "CC BY-SA 2.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/2.0",
        "page": "https://commons.wikimedia.org/wiki/File:Dal_Tadka_01_(36779549481).jpg",
    },
}

_BY_URL = {v["url"]: v for v in COMMONS.values()}


def commons(key: str) -> str:
    return COMMONS[key]["url"]


def photo_credit(url: str) -> dict | None:
    """Who to credit for a photo, as {text, url}; None when it needs no credit."""
    photo = _BY_URL.get(url or "")
    if photo is None:
        return None
    return {
        "text": f"Photo: {photo['author']}, {photo['licence']}, via Wikimedia Commons",
        "url": photo["page"],
    }
