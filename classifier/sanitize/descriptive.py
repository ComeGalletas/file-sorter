"""Ordinary descriptive words aren't names (R-SAN-12; DOC-034.D3, SAN-014).

The `entity` model can take a visible trait (a hair colour, a piece of clothing) for a person's
name, and the trait is then lost from the file name. An entity span made only of the words
below is kept, in the caption's fields and the rendered name only: never in the original file
name or path, where a plain word may well be someone's name (`sanitize_name` never asks).

The list is repo code, fixed and committed; it is not the human's keep list (R-SAN-9), which
stays in `sanitize.yaml` and is separate. Rules for adding a word:

- never a word that is also a given name or a place (rose, amber, violet, hazel, ruby, jade,
  olive, scarlet, iris, lily, robin, orange, jersey and the like): `NAME_LIKE` lists the ones
  the tests pin as absent;
- a colour that is also a common surname goes in `SURNAME_COLOURS`, never in `COLOURS`: it is
  kept only beside a body, clothing or animal word in the same span, from outside
  `SURNAME_LIKE`;
- any other listed word that is also a common surname goes in `SURNAME_LIKE` too (it stays in
  its own set): it is kept only beside a word that is neither in `SURNAME_LIKE` nor a surname
  colour (SAN-014.1.3, the human's list).
"""

import re

COLOURS = frozenset(
    {
        "red", "blue", "yellow", "purple", "pink", "teal", "cyan", "magenta", "beige", "navy",
        "maroon", "turquoise", "cream", "ochre", "slate", "crimson", "pastel", "dark",
        "light", "pale", "bright", "blonde", "blond", "brunette", "colorful", "colourful",
        "multicolored", "multicoloured", "silvery", "reddish", "pinkish", "bluish", "golden",
    }
)  # fmt: skip
# R-SAN-12: colours that are also common surnames; kept only beside a COMPANIONS word.
SURNAME_COLOURS = frozenset({"black", "white", "brown", "green", "gray", "grey", "silver", "gold"})

HAIR = frozenset(
    {
        "hair", "haired", "hairstyle", "ponytail", "ponytails", "pigtails", "twintails", "braid",
        "braids", "braided", "bangs", "fringe", "bun", "curly", "wavy", "straight", "spiky",
        "long", "short", "bald",
    }
)  # fmt: skip
EYES = frozenset({"eye", "eyes", "eyed", "eyelashes", "pupils"})
EARS = frozenset({"ear", "ears", "eared", "pointy", "pointed"})
BODY = frozenset(
    {
        "body", "face", "skin", "skinned", "tail", "tails", "tailed", "wing", "wings", "winged",
        "horn", "horns", "horned", "hand", "hands", "arm", "arms", "leg", "legs", "foot", "feet",
        "head", "freckles", "freckled", "beard", "bearded", "mustache", "moustache", "fang",
        "fangs", "claws", "paws", "fur", "furry", "scales", "muscular", "tall", "slim", "petite",
    }
)  # fmt: skip
CLOTHING = frozenset(
    {
        "dress", "shirt", "skirt", "jacket", "coat", "hoodie", "sweater", "sweatshirt", "scarf",
        "hat", "cap", "hood", "cloak", "cape", "robe", "kimono", "uniform", "armor", "armour",
        "boots", "shoes", "gloves", "socks", "stockings", "tie", "bow", "ribbon", "apron",
        "poncho", "smock", "jeans", "pants", "trousers", "shorts", "vest", "suit", "gown",
        "veil", "crown", "helmet", "mask", "bikini", "swimsuit", "collar", "belt", "sleeves",
        "sleeveless", "overalls", "glasses", "blouse", "corset", "leggings", "necklace",
        "headband", "headphones", "eyepatch", "blindfold", "bowtie", "goggles", "sash",
        "costume",
    }
)  # fmt: skip
# Words that say how something looks (SAN-014.1.3): listed, and they let a surname-like word
# stay, but they are no surname colour's companion (not a body, clothing or animal word).
DESCRIBING = frozenset(
    {"feathered", "hooded", "masked", "armored", "armoured", "striped", "sleeved"}
)
ANIMALS = frozenset(
    {
        "cat", "cats", "kitten", "dog", "dogs", "puppy", "fox", "foxes", "rabbit", "dragon",
        "horse", "pony", "bird", "owl", "mouse", "rat", "deer", "lion", "tiger", "cow", "sheep",
        "goat", "pig", "duck", "frog", "snake", "turtle", "fish", "shark", "whale", "dolphin",
        "butterfly", "bee", "spider", "squirrel", "hamster", "panda", "penguin", "monkey",
        "unicorn", "bunny",
    }
)  # fmt: skip
# Plain kinds of figure and figure styles (the issue's examples: girl, woman, man, boy, elf,
# witch; `angel` is a given name and was taken off, SAN-014.1.3).
FIGURES = frozenset(
    {
        "girl", "girls", "woman", "women", "man", "men", "boy", "boys", "elf", "elves", "anime",
        "cartoon", "chibi", "witch", "knight", "warrior", "maid", "catgirl", "demon", "fairy",
        "mermaid", "robot",
        "ghost", "vampire", "kid", "child", "lady", "person", "character", "figure", "princess",
        "wizard", "mage", "soldier", "ninja", "android", "monster", "creature", "people",
        "couple", "student", "teen",
    }
)  # fmt: skip

# SAN-014.1.3: listed words that are also common surnames. Each stays in its own set above, and
# counts only beside a word that is neither one of these nor a surname colour. SAN-014.2 adds the
# words PR #395's review raised, and `golden`.
SURNAME_LIKE = frozenset(
    {
        "long", "short", "fox", "foxes", "bird", "hood", "knight", "head", "bow", "lion",
        "golden", "teal", "slate", "bunny", "bee", "tiger", "wing", "bright", "crown", "belt",
        "horn", "duck", "light", "cape",
    }
)  # fmt: skip

# Hair, eyes and ears are body words for the surname-colour rule; a surname-like word is never
# a surname colour's companion.
COMPANIONS = (HAIR | EYES | EARS | BODY | CLOTHING | ANIMALS) - SURNAME_LIKE
WORDS = COLOURS | HAIR | EYES | EARS | BODY | CLOTHING | DESCRIBING | ANIMALS | FIGURES

# Never on the list: words that are also given names or places (R-SAN-12). Pinned by the tests.
NAME_LIKE = frozenset(
    {
        "rose", "amber", "violet", "hazel", "ruby", "jade", "olive", "scarlet", "iris", "lily",
        "robin", "ginger", "indigo", "lavender", "auburn", "orange", "jersey", "raven", "fawn",
        "wolf", "bear", "prince", "king", "queen", "bob", "wren", "jay", "lark", "mohawk", "tan",
        "angel",
    }
)  # fmt: skip

_SPLIT = re.compile(r"[\s_-]+")  # R-SAN-12: spaces, `_` and `-` split words


def is_descriptive(span: str) -> bool:
    """True when every word of `span` is a listed descriptive word (R-SAN-12), ignoring case.

    A surname colour counts only when the span also holds a hair, eye, ear, body, clothing or
    animal word that isn't surname-like (`COMPANIONS`). A surname-like word counts only when
    the span also holds a word that is neither surname-like nor a surname colour. A word with
    anything else in it (a digit, an apostrophe, punctuation, a letter outside ASCII) is not
    listed, so the span is replaced: the list fails closed.
    """
    words = [word for word in _SPLIT.split(span.lower()) if word]
    if not words or not all(word in WORDS or word in SURNAME_COLOURS for word in words):
        return False
    if any(word in SURNAME_COLOURS for word in words) and not any(
        word in COMPANIONS for word in words
    ):
        return False
    if any(word in SURNAME_LIKE for word in words) and all(
        word in SURNAME_LIKE or word in SURNAME_COLOURS for word in words
    ):
        return False
    return True
