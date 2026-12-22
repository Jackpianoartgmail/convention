"""Manual subject labels shared by the UI, persistence and caption compilers.

These labels are stored only after an explicit user choice. Advisory predictions
are handled separately and do not modify annotations.
"""

import copy
import json
import re
import threading
from pathlib import Path

import group

RACES = ["Western European", "Eastern European", "Mediterranean", "Nordic", "Black — African", "Afro-American",
         "Latina", "Afro-Latina", "Afro-Middle Eastern", "East Asian", "Southeast Asian", "South Asian", "Middle Eastern", "African mixed race", "Middle Eastern mixed race", "Asian mixed race", "European mixed race", "Mixed-race"]

# Single-choice groups replace their previous value. Other groups accumulate
# independent labels; all sections start empty and stay optional.
GROUPS = [
    {"id": "beauty", "title": "Beauty Tier", "single": True,
     "options": ["Stunning beauty", "Beautiful", "Average looking", "Unattractive"]},
    {"id": "appearance_impression", "title": "Overall Impression", "options": ["Cheap looking"]},
    {"id": "age", "title": "Age", "single": True,
     "options": ["Young", "Middle-aged"]},
    {"id": "face_shape", "title": "Face Shape", "single": True,
     "options": ["Round face", "Oval face", "Long face", "Narrow face", "Wide face"],
     "descriptions": {
         "Round face": "About as wide as it is long, with soft edges.",
         "Oval face": "A bit longer than wide, narrowing gently to the chin.",
         "Long face": "Clearly longer than it is wide.",
         "Narrow face": "Slim from side to side.",
         "Wide face": "Broad across the cheeks."}},
    {"id": "face_details", "title": "Jaw, Chin and Cheeks",
     "options": ["Square jaw", "Narrow jaw", "Pointed chin", "Square chin", "Full cheeks"],
     "descriptions": {
         "Square jaw": "Strong corners where the jaw turns towards the chin.",
         "Narrow jaw": "Tapers quickly below the cheeks.",
         "Pointed chin": "Comes to a small point.",
         "Square chin": "Flat and broad at the bottom.",
         "Full cheeks": "Plump, rounded cheeks."},
     # One jaw and one chin at a time; cheeks are independent.
     "segmented": [{"title": "Jaw", "choices": [
         {"title": "Square", "label": "Square jaw"},
         {"title": "Narrow", "label": "Narrow jaw"}]},
         {"title": "Chin", "choices": [
         {"title": "Pointed", "label": "Pointed chin"},
         {"title": "Square", "label": "Square chin"}]}]},
    {"id": "face", "title": "Facial Archetype / Features", "options": ["Sharp features", "High cheekbones", "Soft features", "Girl-next-door", "Striking features", "Exotic features", "Youthful face", "Mature", "Cute", "Unique facial morphology"]},
    {"id": "makeup_base", "title": "Makeup — Overall Look", "single": True,
     "search_context": "makeup cosmetics overall look",
     "options": ["No makeup", "Natural / invisible makeup", "Soft glam", "Full glam"],
     "note": "Optional. Leave untagged when unsure whether makeup is present.",
     "descriptions": {
         "No makeup": "Use when confident no makeup is being worn.",
         "Natural / invisible makeup": "Subtle, skin-like makeup that looks almost bare.",
         "Soft glam": "Polished but restrained, with softly defined features.",
         "Full glam": "Clearly made-up, with stronger complexion, eye and lip work."}},
    {"id": "makeup_style", "title": "Makeup — Styles / Intensity",
     "search_context": "makeup cosmetics look style intensity",
     "options": ["Heavy / caked-on makeup", "Editorial / artistic makeup", "Stripper glam", "Porn-star glam"],
     "descriptions": {
         "Heavy / caked-on makeup": "Visibly thick or heavily layered makeup.",
         "Editorial / artistic makeup": "Creative, unusual or fashion-led makeup.",
         "Stripper glam": "Exaggerated, high-impact glamour, such as dramatic lashes, contour and glossy lips.",
         "Porn-star glam": "Highly polished, overtly sexualised glamour, often with prominent lashes, sculpted features and defined lips."},
     "note": "Style labels describe the look, not the model’s occupation; styles may overlap."},
    {"id": "makeup_eyes", "title": "Makeup — Eyes", "search_context": "makeup eye cosmetics",
     "options": ["Smoky eyes", "Winged eyeliner", "Heavy eyeliner", "False lashes", "Colourful eyeshadow"],
     "search_aliases": {"Colourful eyeshadow": "colorful eyeshadow"}},
    {"id": "makeup_lips", "title": "Makeup — Lips", "search_context": "makeup lip cosmetics lipstick",
     "options": ["Nude lips", "Glossy lips", "Red lipstick", "Pink lipstick", "Dark lipstick", "Overlined lips"]},
    {"id": "makeup_complexion", "title": "Makeup — Complexion", "search_context": "makeup cosmetics face complexion",
     "options": ["Heavy contour", "Prominent blush", "Highlighted complexion", "Matte finish", "Dewy finish"]},
    {"id": "frame", "title": "Frame / Scale", "options": ["Lanky", "Stocky", "Petite", "Statuesque", "Leggy", "Short legs"]},
    {"id": "build", "title": "Build / Flesh", "options": ["Bone-thin", "Skinny", "Slender", "Soft", "Toned", "Ripped", "Athletic", "Muscular", "Thick", "Voluptuous", "Plump", "Pudgy", "Sexy body"],
     "search_aliases": {"Pudgy": "podgy"}},
    {"id": "bust", "title": "Chest — Clothed Silhouette (Bust)", "single": True,
     "options": ["Flat-chested", "Small bust", "Medium bust", "Full bust", "Large bust"]},
    # Separate from size, so "Nice bust" can be combined with any of them.
    {"id": "bust_quality", "title": "Chest — Clothed Silhouette (Quality)", "single": True,
     "options": ["Nice bust"]},
    {"id": "breasts", "title": "Chest — Bare / Topless (Breasts)", "single": True,
     "options": ["Flat-chested", "Small breasts", "Medium breasts", "Full breasts", "Large breasts"]},
    {"id": "breast_quality", "title": "Bare Chest — Breast Quality", "single": True, "baseline_index": 2,
     "options": ["Perfect breasts", "Nice breasts", "Below-average breasts", "Unattractive breasts"],
     "descriptions": {"Perfect breasts": "+2 — Top tail", "Nice breasts": "+1 — Good",
                      "Below-average breasts": "−1 — Low", "Unattractive breasts": "−2 — Bottom tail"}},
    {"id": "breast_shape", "title": "Bare Chest — Breast Base Shape", "single": True,
     "options": ["Round breasts", "Perky breasts", "Teardrop breasts", "Conical breasts", "Saggy breasts"],
     "descriptions": {
         "Round breasts": "Full on both top and bottom; hemispherical, with no sag.",
         "Perky breasts": "High-set and firm; rounded bottom, straight or natural top, with no sag.",
         "Teardrop breasts": "Sloped top and heavy round bottom, with a slight natural hang.",
         "Conical breasts": "Triangular or cone profile, with a straight top and bottom.",
         "Saggy breasts": "Low-hanging below the crease, with an empty top.",
     }},
    {"id": "breast_modifiers", "title": "Bare Chest — Breast Modifiers", "checkbox": True,
     "options": ["Firm breasts", "Upturned breasts", "Close-set breasts", "Side-set breasts", "Fake breasts"],
     "descriptions": {
         "Firm breasts": "Firm breast tissue with little visible sag; this modifier can be combined with a breast shape.",
         "Upturned breasts": "Angles upward with a ski-slope tilt.",
         "Close-set breasts": "Tight together at the sternum.",
         "Side-set breasts": "Wide gap across the sternum, angled outward.",
         "Fake breasts": "Rigid, sharp upper-pole shelf and tautness.",
     }},
    {"id": "nipple_areola", "title": "Bare Chest — Nipples & Areolas", "checkbox": True,
     "options": ["Erect nipples", "Puffy nipples", "Flat nipples", "Inverted nipples", "Small areolas", "Large areolas",
                 "Left nipple pierced", "Right nipple pierced", "Near nipple pierced", "Far nipple pierced",
                 "Upper nipple pierced", "Lower nipple pierced", "Both nipples pierced"],
     "segmented": [{"title": "Pierced", "note": "camera-relative", "contextual_sides": True, "choices": [
         {"title": "Left", "label": "Left nipple pierced"},
         {"title": "Right", "label": "Right nipple pierced"},
         {"title": "Near", "label": "Near nipple pierced"},
         {"title": "Far", "label": "Far nipple pierced"},
         {"title": "Upper", "label": "Upper nipple pierced"},
         {"title": "Lower", "label": "Lower nipple pierced"},
         {"title": "Both", "label": "Both nipples pierced"}]}]},
    {"id": "lower_body_quality", "title": "Lower Body — Quality", "single": True, "baseline_index": 2,
     "options": ["Perfect lower body", "Great lower body", "Plain lower body", "Unattractive lower body"],
     "descriptions": {"Perfect lower body": "+2 — Top tail", "Great lower body": "+1 — Good",
                      "Plain lower body": "−1 — Low", "Unattractive lower body": "−2 — Bottom tail"},
     "note": "For front, side or rear views."},
    {"id": "lower_body", "title": "Lower Body — Pelvic Accents", "checkbox": True,
     "options": ["Hourglass", "Wide hips", "Narrow hips", "Hip dips", "Thick thighs", "Developed thighs", "Thigh gap", "Defined pelvic and inner-thigh contours", "Full glutes"],
     "descriptions": {"Hourglass": "Waist-to-hip ratio.", "Hip dips": "Side indentation on the outer hip.",
                      "Defined pelvic and inner-thigh contours": "Visible lower-abdominal, groin and inner-thigh contours, including V-creases where present.",
                      "Full glutes": "Existing glute label, retained for compatibility."},
     "search_aliases": {"Defined pelvic and inner-thigh contours": "defined thigh anatomy pelvic contours groin v line v-line"},
     "note": "Use pelvic accents when visible. Full glutes is retained from the earlier schema."},
    {"id": "glute_size", "title": "Glutes — Size", "single": True, "baseline_index": 2,
     "baseline_label": "Untagged / medium", "note": "For visible glutes in side or rear views.",
     "options": ["Flat ass", "Small ass", "Full ass", "Big ass"]},
    {"id": "glute_shape", "title": "Glutes — Base Shape", "single": True,
     "note": "For visible glutes in side or rear views.",
     "options": ["Bubble butt", "Soft bubble butt", "Hard bubble butt",
                 "Round ass", "Small round ass", "Big round ass", "Peach-shaped ass", "Square ass", "Saggy ass"],
     "descriptions": {"Bubble butt": "Full on top and bottom, with spherical projection.",
                      "Round ass": "Circular outline in a direct rear view; says nothing about how far it sticks out.",
                      "Peach-shaped ass": "Tapers at the waist, full at the bottom.",
                      "Square ass": "Straight vertical sides and a boxy contour.",
                      "Saggy ass": "Low-hanging fold over the hamstrings."},
     "segmented": [{"title": "Bubble butt", "choices": [
         {"title": "Bubble", "label": "Bubble butt"},
         {"title": "Soft", "label": "Soft bubble butt"},
         {"title": "Hard", "label": "Hard bubble butt"}]},
         {"title": "Round ass", "choices": [
         {"title": "Round", "label": "Round ass"},
         {"title": "Small", "label": "Small round ass"},
         {"title": "Big", "label": "Big round ass"}]}]},
    {"id": "glute_modifiers", "title": "Glutes — Modifiers", "checkbox": True,
     "note": "For visible glutes; contour and projection tags do not specify camera angle.",
     "options": ["Perky ass", "Fake ass", "Rounded glute contour", "Full glute contour", "Flat glute contour", "Pronounced glute projection"],
     "descriptions": {"Perky ass": "High-set, tight crease, with no hang.",
                      "Fake ass": "Unnatural hip flare with thin thighs, if present."}},
    {"id": "lower_anatomy", "title": "Lower Anatomy Detail",
     "search_context": "lower anatomy detail vulva labia",
     "note": "Optional. Inner labia and outer bulbs are described separately; pick one of each.",
     "options": ["Innie", "Peeking outie", "Winged outie", "Draped outie", "Knotted outie",
                 "Closed outer bulbs", "Parted outer bulbs", "Engorged outer bulbs",
                 "Slightly engorged outer bulbs", "Moderately engorged outer bulbs", "Very engorged outer bulbs",
                 "Flat outer bulbs", "Darker outer bulbs", "Slightly darker outer bulbs",
                 "Moderately darker outer bulbs", "Very dark outer bulbs", "Two-tone"],
     # Retired choice: kept so images already tagged with it do not lose it.
     "hidden_options": ["Flat outer bulbs"],
     "segmented": [{"title": "Inner labia", "choices": [
         {"title": "Innie", "label": "Innie"},
         {"title": "Peeking", "label": "Peeking outie"},
         {"title": "Winged", "label": "Winged outie"},
         {"title": "Draped", "label": "Draped outie"},
         {"title": "Knotted", "label": "Knotted outie"}]},
         {"title": "Outer bulbs", "conflicts": {
             "Closed outer bulbs": ["Parted outer bulbs", "Engorged outer bulbs", "Slightly engorged outer bulbs", "Moderately engorged outer bulbs", "Very engorged outer bulbs", "Flat outer bulbs"],
             "Parted outer bulbs": ["Closed outer bulbs", "Engorged outer bulbs", "Slightly engorged outer bulbs", "Moderately engorged outer bulbs", "Very engorged outer bulbs", "Flat outer bulbs"]},
          "choices": [
         {"title": "Closed", "label": "Closed outer bulbs"},
         {"title": "Parted", "label": "Parted outer bulbs"}]},
         {"title": "Engorged", "conflicts": {
             "Engorged outer bulbs": ["Closed outer bulbs", "Parted outer bulbs", "Slightly engorged outer bulbs", "Moderately engorged outer bulbs", "Very engorged outer bulbs", "Flat outer bulbs"],
             "Slightly engorged outer bulbs": ["Closed outer bulbs", "Parted outer bulbs", "Engorged outer bulbs", "Moderately engorged outer bulbs", "Very engorged outer bulbs", "Flat outer bulbs"],
             "Moderately engorged outer bulbs": ["Closed outer bulbs", "Parted outer bulbs", "Engorged outer bulbs", "Slightly engorged outer bulbs", "Very engorged outer bulbs", "Flat outer bulbs"],
             "Very engorged outer bulbs": ["Closed outer bulbs", "Parted outer bulbs", "Engorged outer bulbs", "Slightly engorged outer bulbs", "Moderately engorged outer bulbs", "Flat outer bulbs"]},
          "choices": [
         {"title": "Engorged", "label": "Engorged outer bulbs"},
         {"title": "Slightly", "label": "Slightly engorged outer bulbs"},
         {"title": "Moderately", "label": "Moderately engorged outer bulbs"},
         {"title": "Very", "label": "Very engorged outer bulbs"}]},
         {"title": "Darker outer bulbs", "choices": [
         {"title": "Darker", "label": "Darker outer bulbs"},
         {"title": "Slightly", "label": "Slightly darker outer bulbs"},
         {"title": "Moderately", "label": "Moderately darker outer bulbs"},
         {"title": "Very dark", "label": "Very dark outer bulbs"}]},
         {"title": "Contrast", "choices": [
         {"title": "Two-tone", "label": "Two-tone"}]}]},
    {"id": "pubic_hair_amount", "title": "Pubic Hair — Length / Amount", "single": True,
     "search_context": "pubic hair length amount grooming",
     "note": "Optional. Shaved / hairless clears any saved shape and distribution; Undo restores them.",
     "options": ["Shaved / hairless", "Stubble", "Trimmed", "Growing-out pubic hair", "Natural / full bush"],
     "descriptions": {"Growing-out pubic hair": "Longer than stubble but not a full bush; regrowth without a freshly groomed appearance."},
     "search_aliases": {"Growing-out pubic hair": "growing out regrowth grown out pubic hair"}},
    {"id": "pubic_hair_shape", "title": "Pubic Hair — Shape", "single": True,
     "search_context": "pubic hair shape grooming",
     "note": "Optional; choose a shape only when hair is present. Other covers novelty shapes.",
     "options": ["Natural / unshaped", "Bikini line", "Triangle", "Wedge", "Landing strip", "Other shaped / novelty"],
     "descriptions": {"Wedge": "A shape between a triangle and a landing strip."}},
    {"id": "pubic_hair_distribution", "title": "Pubic Hair — Distribution", "single": True,
     "search_context": "pubic hair distribution density edges",
     "note": "Optional; describes distribution independently of length or shape.",
     "options": ["Dense centre, sparse edges"],
     "search_aliases": {"Dense centre, sparse edges": "dense center sparse edges pubic hair"},
     "descriptions": {"Dense centre, sparse edges": "Concentrated centrally with thinner growth around the edges."}},
    {"id": "skin_tone", "title": "Skin Tone", "checkbox": True, "hidden_options": ["Olive skin", "Golden skin tone"],
     "options": ["Pale skin", "Fair skin", "Olive skin", "Warm skin tone", "Golden skin tone", "Orange skin tone", "Tanned skin", "Light brown skin", "Dark brown skin", "Black skin"]},
    {"id": "skin_undertone", "title": "Skin Undertone", "checkbox": True,
     "options": ["Olive undertone", "Golden undertone", "Bronze undertone", "Copper undertone", "Tawny undertone", "Caramel undertone", "Gravy undertone", "Rosy undertone", "Neutral undertone", "Desaturated undertone"],
     "search_aliases": {"Golden undertone": "golden skin tone golden skin"},
     "descriptions": {"Gravy undertone": "Rich Black skin coloring.", "Desaturated undertone": "Muted skin coloring with low saturation."}},
    {"id": "skin_details", "title": "Skin Surface / Details", "hidden_options": ["Oiled skin", "Rosy undertones"],
     "options": ["Fine body hair", "Freckled", "Tan lines", "Subtle tan lines", "Moderate tan lines", "Prominent tan lines", "Rosy undertones", "Glowing skin", "Shiny skin", "Slightly shiny skin", "Moderately shiny skin", "Very shiny skin", "Oiled skin",
                 "Lightly oiled skin", "Lathered in oil", "Sweaty skin", "Damp skin", "Soaked skin", "Tattooed", "Textured skin", "Contour striae", "Fresh mottled complexion"],
     # One strength of tan lines and of shine at a time.
     "segmented": [{"title": "Tan lines", "choices": [
         {"title": "Tan lines", "label": "Tan lines"},
         {"title": "Subtle", "label": "Subtle tan lines"},
         {"title": "Moderate", "label": "Moderate tan lines"},
         {"title": "Prominent", "label": "Prominent tan lines"}]},
         {"title": "Shiny skin", "choices": [
         {"title": "Shiny", "label": "Shiny skin"},
         {"title": "Slightly", "label": "Slightly shiny skin"},
         {"title": "Moderately", "label": "Moderately shiny skin"},
         {"title": "Very", "label": "Very shiny skin"}]}]},
    {"id": "skin_quality", "title": "Skin Quality", "single": True,
     "options": ["High quality skin", "Low quality skin"]},
    {"id": "bokeh", "title": "Bokeh / Background Blur", "single": True,
     "options": ["Slight bokeh", "Moderate bokeh", "Full bokeh"],
     "descriptions": {
         "Slight bokeh": "Subtle background blur; the setting remains mostly recognizable.",
         "Moderate bokeh": "Noticeable background blur with the subject clearly separated from the setting.",
         "Full bokeh": "Strong, creamy background blur with the setting largely out of focus.",
     }},
    {"id": "hair_pattern", "title": "Hair — Pattern / Type", "options": ["Straight hair", "Wavy hair", "Wavy hair with tendril ends", "Curly hair", "Coily hair", "Tight helical curls", "Afro"],
     "descriptions": {"Wavy hair with tendril ends": "Wavy throughout, with many individual ends curling around into tendrils.",
                      "Tight helical curls": "Small, tightly wound spiral curls."}},
    {"id": "hair_texture", "title": "Hair — Texture / Weight", "options": ["Thick hair", "Thin hair", "Heavy hair", "Voluminous hair", "Wispy hair", "Soft hair", "Silky hair", "Shiny hair", "Coarse hair", "Frizzy hair", "Tousled hair", "Dry hair", "Damp hair", "Wet hair"]},
    {"id": "hair_style", "title": "Hair — Style", "options": [
        "Permed hair", "Permed wavy", "Permed curly", "Permed coily", "Braids", "Box braids", "Cornrows", "Locs", "Twists", "Bun", "Single top bun", "Double top buns", "Afro puffs",
        "Half-up hair", "Bangs", "Plaits", "Pigtails", "Tied up hair", "Tied back hair", "Middle parting", "Side parting", "Scraped back hair", "Side ponytail", "Back ponytail", "Top ponytail", "Fountain ponytail",
        "Pompadour", "Pixie cut", "Slicked back pixie", "Side swept pixie", "Tendrils", "Side fade", "Shaven sides", "Halo frizz"],
     "search_aliases": {"Side fade": "fade faded sides", "Shaven sides": "shaved sides shaved side",
                        "Slicked back pixie": "slicked-back pixie cut", "Side swept pixie": "side-swept pixie cut"},
     "segmented": [{"title": "Top bun", "choices": [
                        {"title": "Single", "label": "Single top bun"},
                        {"title": "Double", "label": "Double top buns"}]},
                   {"title": "Ponytail", "note": "Side + Top can be combined",
                    "choices": [{"title": "Side", "label": "Side ponytail"},
                                {"title": "Back", "label": "Back ponytail"},
                                {"title": "Top", "label": "Top ponytail"}],
                    "conflicts": {"Side ponytail": ["Back ponytail"],
                                  "Back ponytail": ["Side ponytail", "Top ponytail"],
                                  "Top ponytail": ["Back ponytail"]}}]},
    {"id": "hair_length", "title": "Hair — Length", "single": True,
     "options": ["Buzzcut", "Cropped hair", "Short hair", "Bob cut", "Medium length hair", "Shoulder-length hair", "Long hair", "Waist-length hair"]},
    {"id": "hair_color", "title": "Hair — Color", "options": [
        "White blonde", "Platinum blonde", "Blonde", "Golden blonde", "Honey blonde", "Straw blonde hair", "Yellow blonde hair", "Rustic blonde", "Dirty blonde", "Light brown hair", "Golden brown hair", "Caramel brown hair", "Cinnamon brown hair", "Chestnut brown hair", "Mahogany brown hair", "Chocolate brown hair", "Espresso brown hair", "Ash brown hair", "Brunette", "Black hair", "Ginger", "Auburn", "Red hair", "Grey hair", "Dyed hair",
        "Ombré hair", "Sombré hair", "Shadow roots", "Root smudge", "Balayage", "Highlights", "Lowlights", "Dip-dyed hair"],
     "descriptions": {
         "Ombré hair": "A noticeable gradient, usually darker at the roots and lighter at the ends.",
         "Sombré hair": "A softer, subtler ombré gradient.",
         "Shadow roots": "Darker roots blended into lighter hair.",
         "Root smudge": "A soft blend from the roots into the rest of the hair.",
         "Balayage": "Hand-painted color, often creating softly blended lighter sections.",
         "Highlights": "Lighter strands throughout the hair.",
         "Lowlights": "Darker strands throughout the hair.",
         "Dip-dyed hair": "A more abrupt color change at the ends."}},
]
# Clothing is written on its own CLOTHING line, not under Beauty / Appearance.
TRANSPARENT_TOPS = ("Top", "T-shirt", "Tank top", "Crop top", "Blouse", "Shirt", "Bra",
                    "Bikini top", "Dress", "Bodysuit", "Swimsuit", "Lingerie", "Bodystocking")
TRANSPARENT_BOTTOMS = ("Panties", "Thong", "G-string", "Bikini bottoms", "Skirt", "Shorts",
                       "Leggings", "Tights")


def _transparent_plate(title, items):
    # An empty conflict list lets several garments be on at once.
    return {"title": title, "conflicts": {},
            "choices": [{"title": item, "label": "Transparent " + (item if item == "T-shirt" else item[0].lower() + item[1:])}
                        for item in items]}


_CLOTHING_PLATES = [_transparent_plate("Transparent tops and full body", TRANSPARENT_TOPS),
                    _transparent_plate("Transparent bottoms", TRANSPARENT_BOTTOMS)]
# Full caption sentences. "Nipples" is deliberately never written: it pulls
# image models towards topless output.
POKIES_GARMENTS = ("Top", "Dress", "Shirt", "Bra", "Bodysuit")
POKIES_STRENGTHS = {"Faint": "slightly raised in two small points",
                    "Visible": "raised into two small points",
                    "Prominent": "sharply raised into two points"}
CLOTHING_CAPTIONS = {
    f"{strength} pokies ({garment.lower()})":
        f"Her {garment.lower()} has {strength.lower()} pokies, the fabric {shape}"
    for garment in POKIES_GARMENTS for strength, shape in POKIES_STRENGTHS.items()
}


def _pokies_plate(garment):
    # Picking any pokies tag replaces the previous one, whatever the garment.
    mine = [f"{strength} pokies ({garment.lower()})" for strength in POKIES_STRENGTHS]
    return {"title": f"{garment} pokies",
            "conflicts": {label: [other for other in CLOTHING_CAPTIONS if other != label] for label in mine},
            "choices": [{"title": strength, "label": label} for strength, label in zip(POKIES_STRENGTHS, mine)]}


_CLOTHING_PLATES += [_pokies_plate(garment) for garment in POKIES_GARMENTS]

# How underwear and bottoms sit. "Riding up" is reserved for skirts and dresses.
UNDERWEAR = ("Panties", "Thong", "G-string", "Bikini bottoms")
THICK_BOTTOMS = ("Pants", "Jeans", "Leggings", "Shorts", "Tights", "Swimsuit", "Bodysuit")
FRONT_FITS = {"Wedged": UNDERWEAR, "Cameltoe": THICK_BOTTOMS, "Deep cameltoe": THICK_BOTTOMS}
REAR_FITS = {"Wedgie": UNDERWEAR, "Buried": UNDERWEAR}
FIT_SENTENCES = {"Cameltoe": "{} with a cameltoe", "Deep cameltoe": "{} with a deep cameltoe",
                 "Wedgie": "{} with a wedgie", "Buried": "{} buried between bare cheeks"}


def _fit_label(fit, garment):
    return f"{fit} ({garment if garment == 'G-string' else garment.lower()})"


FRONT_FIT_LABELS = [_fit_label(fit, item) for fit, items in FRONT_FITS.items() for item in items]
# Wedged wording depends on the outer bulb tags, so it is composed per image.
FIT_CAPTIONS = {_fit_label(fit, item): FIT_SENTENCES[fit].format(item)
                for fits in (FRONT_FITS, REAR_FITS) for fit, items in fits.items()
                if fit in FIT_SENTENCES for item in items}


def _fit_plate(fit, items, position):
    # One front fit and one rear fit at a time; front and rear can be combined.
    labels = [_fit_label(f, item) for f, group_items in position.items() for item in group_items]
    return {"title": fit,
            "conflicts": {_fit_label(fit, item): [l for l in labels if l != _fit_label(fit, item)] for item in items},
            "choices": [{"title": item, "label": _fit_label(fit, item)} for item in items]}


_CLOTHING_PLATES += [_fit_plate(fit, items, position)
                     for position in (FRONT_FITS, REAR_FITS) for fit, items in position.items()]
GROUPS.append({"id": "clothing", "title": "Clothing",
               "options": ["Bust-hugging top"] + [c["label"] for p in _CLOTHING_PLATES for c in p["choices"]],
               "segmented": _CLOTHING_PLATES})
BY_ID = {group['id']: group for group in GROUPS}

# Persisted display wording overrides preserve stable annotation IDs.
_CUSTOM_WORDING_PATH = Path(__file__).resolve().parent / ".convention_beauty_wording.json"
_custom_wording_lock = threading.Lock()

def custom_wording():
    try:
        data = json.loads(_CUSTOM_WORDING_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

_CUSTOM_Y_PATH = Path(__file__).resolve().parent / ".convention_beauty_y_choices.json"
_CUSTOM_DISPLAY_PATH = Path(__file__).resolve().parent / ".convention_beauty_display_labels.json"
_CUSTOM_Z_PATH = Path(__file__).resolve().parent / ".convention_beauty_z_choices.json"

def custom_display_labels():
    try:
        data = json.loads(_CUSTOM_DISPLAY_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def _set_custom_display_label(group_id, label, display_label):
    if not isinstance(display_label, str) or not display_label.strip() or len(display_label.strip()) > 80:
        raise ValueError("Enter an option name between 1 and 80 characters")
    data = custom_display_labels()
    value = display_label.strip()
    if value == label: data.get(group_id, {}).pop(label, None)
    else: data.setdefault(group_id, {})[label] = value
    data = {k:v for k,v in data.items() if v}
    _CUSTOM_DISPLAY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def custom_y_choices():
    try:
        data = json.loads(_CUSTOM_Y_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def custom_z_choices():
    try:
        data = json.loads(_CUSTOM_Z_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def set_custom_beauty_option(group_id, label, wording, y_choices, display_label=None, z_choices=None):
    if not isinstance(y_choices, list) or len(y_choices) > 100 or any(not isinstance(x, str) or not x.strip() or len(x.strip()) > 80 for x in y_choices):
        raise ValueError("Enter up to 100 body-part choices, each 1-80 characters")
    if z_choices is None: z_choices = []
    if not isinstance(z_choices, list) or len(z_choices) > 100 or any(not isinstance(x, str) or not x.strip() or len(x.strip()) > 80 for x in z_choices):
        raise ValueError("Enter up to 100 magnitude choices, each 1-80 characters")
    if len({x.strip().casefold() for x in z_choices}) != len(z_choices):
        raise ValueError("Magnitude choices must be unique")
    display_label = label if display_label is None else display_label
    if not isinstance(display_label, str) or not display_label.strip() or len(display_label.strip()) > 80:
        raise ValueError("Enter an option name between 1 and 80 characters")
    if len({x.strip().casefold() for x in y_choices}) != len(y_choices):
        raise ValueError("Body-part choices must be unique")
    if not isinstance(wording, str): raise ValueError("Enter option wording")
    has_y = bool(re.search(r"(?<![A-Za-z0-9])Y(?![A-Za-z0-9])", wording))
    if not has_y and y_choices:
        raise ValueError("Add body-part choices only when the wording contains standalone Y")
    has_z = bool(re.search(r"(?<![A-Za-z0-9])Z(?![A-Za-z0-9])", wording))
    if has_y and not y_choices:
        raise ValueError("Add at least one body-part choice for Y")
    if not has_y and y_choices:
        raise ValueError("Add body-part choices only when wording contains standalone Y")
    if has_z and not z_choices:
        raise ValueError("Add at least one magnitude choice for Z")
    if not has_z and z_choices:
        raise ValueError("Add magnitude choices only when wording contains standalone Z")
    wording_data = set_custom_wording(group_id, label, wording)
    display_data = _set_custom_display_label(group_id, label, display_label if display_label is not None else label)
    choices = custom_y_choices()
    clean = [x.strip() for x in y_choices]
    if clean: choices.setdefault(group_id, {})[label] = clean
    else:
        choices.get(group_id, {}).pop(label, None)
        if not choices.get(group_id): choices.pop(group_id, None)
    _CUSTOM_Y_PATH.write_text(json.dumps(choices, ensure_ascii=False, indent=2), encoding="utf-8")
    z_data = custom_z_choices()
    clean_z = [x.strip() for x in z_choices]
    if clean_z: z_data.setdefault(group_id, {})[label] = clean_z
    else:
        z_data.get(group_id, {}).pop(label, None)
        if not z_data.get(group_id): z_data.pop(group_id, None)
    _CUSTOM_Z_PATH.write_text(json.dumps(z_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return wording_data, choices, display_data, z_data

def set_custom_wording(group_id, label, wording):
    if group_id not in BY_ID or label not in BY_ID[group_id]["options"]:
        raise ValueError("Unknown Beauty option")
    if not isinstance(wording, str) or not wording.strip() or len(wording.strip()) > 120:
        raise ValueError("Enter wording between 1 and 120 characters")
    wording = wording.strip()
    if re.search(r"(?<![A-Za-z0-9])X(?![A-Za-z0-9])", wording):
        raise ValueError("Beauty wording supports Y and Z only; X is not available")
    with _custom_wording_lock:
        data = custom_wording()
        if wording == label: data.get(group_id, {}).pop(label, None)
        else: data.setdefault(group_id, {})[label] = wording
        data = {k:v for k,v in data.items() if v}
        _CUSTOM_WORDING_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data

# UI-only grouping: the individual group ids remain the persistence and
# exclusivity boundaries, so changing the layout never changes saved captions.
TABS = [
    {"id": "beauty", "title": "Beauty Tier", "groups": ["beauty", "appearance_impression", "age", "hair_pattern", "hair_texture", "hair_style", "hair_length", "hair_color"]},
    {"id": "face", "title": "Face", "groups": ["face_shape", "face_details", "face"]},
    {"id": "makeup", "title": "Makeup", "groups": ["makeup_base", "makeup_style", "makeup_eyes", "makeup_lips", "makeup_complexion"]},
    {"id": "body", "title": "Body", "groups": ["frame", "build", "skin_details", "skin_quality", "bokeh"]},
    {"id": "lower", "title": "Lower Body", "groups": ["lower_body_quality", "lower_body", "glute_size", "glute_shape", "glute_modifiers", "lower_anatomy", "pubic_hair_amount", "pubic_hair_shape", "pubic_hair_distribution"]},
    {"id": "chest", "title": "Chest", "groups": ["bust", "bust_quality", "breasts", "breast_quality", "breast_shape", "breast_modifiers", "nipple_areola"]},
    {"id": "clothing", "title": "Clothing", "groups": ["clothing"]},
]

# Skin tone stays stored under beauty_tags for saved-caption compatibility,
# but is edited and reset from the Race tab.
RACE_SKIN_GROUPS = ("skin_tone", "skin_undertone")

# User-defined tagging shortcuts, not biological rules. Do not silently
# rewrite previously saved combinations that fall outside these filters.
SKIN_TONE_RESTRICTIONS = {
    "Black — African": ("Pale skin", "Fair skin"),
    "Afro-American": ("Pale skin", "Fair skin"),
    "Western European": ("Black skin",),
    "Eastern European": ("Black skin",),
    "Nordic": ("Black skin",),
}

# The color names are presentation only; headings identify each group even
# when colors cannot be distinguished.
GROUP_COLORS = {
    "makeup_base": "green", "makeup_style": "violet", "makeup_eyes": "blue", "makeup_lips": "rose", "makeup_complexion": "amber",
    "race": "blue", "beauty": "green", "appearance_impression": "indigo", "skin_quality": "rose", "age": "slate", "face_shape": "violet", "face_details": "teal", "face": "blue", "frame": "teal", "build": "blue", "lower_body": "amber",
    "lower_body_quality": "green", "glute_size": "violet", "glute_shape": "blue", "glute_modifiers": "teal", "lower_anatomy": "violet",
    "pubic_hair_amount": "rose", "pubic_hair_shape": "slate", "pubic_hair_distribution": "indigo",
    "bust": "teal", "bust_quality": "green", "breasts": "violet", "breast_quality": "green", "breast_shape": "blue", "breast_modifiers": "amber",
    "nipple_areola": "rose", "skin_tone": "amber", "skin_undertone": "rose", "skin_details": "green",
    "clothing": "indigo", "hair_pattern": "blue", "hair_texture": "violet", "hair_style": "rose", "hair_length": "teal", "hair_color": "amber",
}


PIERCING_SIDE_LABELS = frozenset(f'{side} nipple pierced' for side in ('Left', 'Right', 'Near', 'Far', 'Upper', 'Lower'))

PUBIC_HAIR_AMOUNTS = {
    'Shaved / hairless': 'Shaved pubic area',
    'Stubble': 'Pubic hair stubble',
    'Trimmed': 'Trimmed pubic hair',
    'Growing-out pubic hair': 'Growing-out pubic hair',
    'Natural / full bush': 'Natural, full pubic hair',
}
PUBIC_HAIR_SHAPES = {
    'Natural / unshaped': ('unshaped', 'Unshaped pubic hair'),
    'Bikini line': ('with a groomed bikini line', 'Pubic hair with a groomed bikini line'),
    'Triangle': ('shaped into a triangle', 'Pubic hair shaped into a triangle'),
    'Wedge': ('shaped into a wedge', 'Pubic hair shaped into a wedge'),
    'Landing strip': ('shaped into a landing strip', 'Pubic hair shaped into a landing strip'),
    'Other shaped / novelty': ('shaped into a decorative design', 'Pubic hair shaped into a decorative design'),
}


def pubic_hair_caption(labels):
    """Compile only explicit choices; shape alone never infers a length."""
    amounts = labels.get('pubic_hair_amount', [])
    shapes = labels.get('pubic_hair_shape', [])
    if not isinstance(amounts, list): amounts = []
    if not isinstance(shapes, list): shapes = []
    amount = next((key for key in PUBIC_HAIR_AMOUNTS if key in amounts), None)
    shape = next((key for key in PUBIC_HAIR_SHAPES if key in shapes), None)
    if amount == 'Shaved / hairless': return PUBIC_HAIR_AMOUNTS[amount]
    if amount and shape:
        suffix = PUBIC_HAIR_SHAPES[shape][0]
        text = PUBIC_HAIR_AMOUNTS[amount] + (', ' if shape == 'Natural / unshaped' else ' ') + suffix
    else:
        text = PUBIC_HAIR_AMOUNTS[amount] if amount else PUBIC_HAIR_SHAPES[shape][1] if shape else None
    distribution = labels.get('pubic_hair_distribution', [])
    if isinstance(distribution, list) and 'Dense centre, sparse edges' in distribution:
        text = (text or 'Pubic hair') + ', dense in the centre with sparser edges'
    return text


# Fine body hair is a hair annotation, not a skin characteristic. Known skin
# labels are rendered explicitly so the description never infers a new tag.
SKIN_DETAIL_CAPTIONS = {
    'Freckled': 'freckled skin', 'Tan lines': 'tan lines',
    'Subtle tan lines': 'subtle tan lines', 'Moderate tan lines': 'moderate tan lines',
    'Prominent tan lines': 'prominent tan lines',
    'Rosy undertones': 'rosy undertones', 'Glowing skin': 'glowing skin',
    'Shiny skin': 'shiny skin', 'Oiled skin': 'oiled skin',
    'Slightly shiny skin': 'slightly shiny skin', 'Moderately shiny skin': 'moderately shiny skin',
    'Very shiny skin': 'very shiny skin',
    'Lightly oiled skin': 'lightly oiled skin', 'Lathered in oil': 'skin lathered in oil',
    'Sweaty skin': 'sweaty skin', 'Damp skin': 'damp skin', 'Soaked skin': 'soaked skin',
    'Tattooed': 'tattooed skin', 'Textured skin': 'textured skin',
    'Contour striae': 'contour striae', 'Fresh mottled complexion': 'fresh mottled complexion',
}
SKIN_ADJECTIVES = {
    'Freckled': 'freckled', 'Glowing skin': 'glowing', 'Shiny skin': 'shiny',
    'Slightly shiny skin': 'slightly shiny', 'Moderately shiny skin': 'moderately shiny',
    'Very shiny skin': 'very shiny',
    'Oiled skin': 'oiled', 'Lightly oiled skin': 'lightly oiled',
    'Sweaty skin': 'sweaty', 'Damp skin': 'damp', 'Soaked skin': 'soaked',
    'Tattooed': 'tattooed', 'Textured skin': 'textured',
}
SKIN_TONE_ADJECTIVES = {
    'Pale skin': 'pale', 'Fair skin': 'fair', 'Olive skin': 'olive',
    'Warm skin tone': 'warm-toned', 'Golden skin tone': 'golden-toned', 'Orange skin tone': 'orange-toned',
    'Tanned skin': 'tanned', 'Light brown skin': 'light brown',
    'Dark brown skin': 'dark brown', 'Black skin': 'black',
}


def join_descriptions(parts):
    if len(parts) <= 1: return ''.join(parts)
    if len(parts) == 2: return ' and '.join(parts)
    return ', '.join(parts[:-1]) + ' and ' + parts[-1]


def migrate_black_race_label(state):
    """Rename the legacy Black race label to Black — African, preserving assignments."""
    if not isinstance(state, dict):
        return
    if state.get('subject_race') == 'Black':
        state['subject_race'] = 'Black — African'
    data = state.get('group_race_skin')
    if not isinstance(data, dict):
        return
    people = list(data.get('slots', {}).values()) if isinstance(data.get('slots'), dict) else []
    people.append(data.get('man_labels'))
    for person in people:
        if isinstance(person, dict) and person.get('race') == 'Black':
            person['race'] = 'Black — African'
    counts = data.get('counts')
    races = counts.get('race') if isinstance(counts, dict) else None
    if isinstance(races, dict) and 'Black' in races:
        old = races.pop('Black')
        if 'Black — African' not in races:
            races['Black — African'] = old
        elif isinstance(old, int) and not isinstance(old, bool) and isinstance(races['Black — African'], int) and not isinstance(races['Black — African'], bool):
            races['Black — African'] = max(old, races['Black — African'])


def migrate_podgy_label(state):
    """Rename the old spelling in image-wide and per-model build tags."""
    if not isinstance(state, dict): return

    def rename(tags):
        values = tags.get('build') if isinstance(tags, dict) else None
        if not isinstance(values, list) or 'Podgy' not in values: return
        renamed = []
        for value in values:
            if value == 'Podgy': value = 'Pudgy'
            if value == 'Pudgy' and value in renamed: continue
            renamed.append(value)
        tags['build'] = renamed

    rename(state.get('beauty_tags'))
    group_data = state.get('group_race_skin')
    if not isinstance(group_data, dict): return
    slots = group_data.get('slots')
    people = list(slots.values()) if isinstance(slots, dict) else []
    people.append(group_data.get('man_labels'))
    for person in people:
        if isinstance(person, dict): rename(person.get('beauty_tags'))
    counts = group_data.get('beauty_counts')
    builds = counts.get('build') if isinstance(counts, dict) else None
    if isinstance(builds, dict) and 'Podgy' in builds:
        old = builds.pop('Podgy')
        # Overlapping anonymous counts cannot be combined without inventing people.
        if 'Pudgy' not in builds: builds['Pudgy'] = old
        elif isinstance(old, int) and not isinstance(old, bool) and isinstance(builds['Pudgy'], int) and not isinstance(builds['Pudgy'], bool):
            builds['Pudgy'] = max(old, builds['Pudgy'])


def migrate_lower_anatomy_labels(state):
    """Rename earlier short tags, including per-model and group count tags."""
    if not isinstance(state, dict): return
    names = {'Darker': 'Darker outer bulbs', 'Closed': 'Closed outer bulbs',
             'Parted': 'Parted outer bulbs', 'Flat': 'Flat outer bulbs'}

    def rename(tags):
        values = tags.get('lower_anatomy') if isinstance(tags, dict) else None
        if isinstance(values, list) and set(values) & set(names):
            tags['lower_anatomy'] = [names.get(value, value) for value in values]

    rename(state.get('beauty_tags'))
    group_data = state.get('group_race_skin')
    if not isinstance(group_data, dict): return
    slots = group_data.get('slots')
    people = list(slots.values()) if isinstance(slots, dict) else []
    people.append(group_data.get('man_labels'))
    for person in people:
        if isinstance(person, dict): rename(person.get('beauty_tags'))
    counts = group_data.get('beauty_counts')
    chosen = counts.get('lower_anatomy') if isinstance(counts, dict) else None
    if isinstance(chosen, dict):
        for old, new in names.items():
            if old in chosen: chosen[new] = chosen.pop(old)


def migrate_lower_body_labels(state):
    """Rename the old manual plate without losing other saved selections."""
    if not isinstance(state, dict): return
    tags = state.get('beauty_tags')
    values = tags.get('lower_body') if isinstance(tags, dict) else None
    if not isinstance(values, list) or 'Defined thigh anatomy' not in values: return
    renamed = []
    for value in values:
        if value == 'Defined thigh anatomy': value = 'Defined pelvic and inner-thigh contours'
        if value == 'Defined pelvic and inner-thigh contours' and value in renamed: continue
        renamed.append(value)
    tags['lower_body'] = renamed


# Normalize old skin choices on load while retaining every explicit label.
# The caption compiler also applies this to a private copy of older states.
def migrate_skin_undertones(state):
    if not isinstance(state, dict): return
    tags = state.get('beauty_tags')
    if isinstance(tags, dict):
        dest = tags.get('skin_undertone', [])
        if isinstance(dest, list):
            dest = list(dest)
            for source, old, new in (('skin_tone', 'Olive skin', 'Olive undertone'),
                                     ('skin_tone', 'Golden skin tone', 'Golden undertone'),
                                     ('skin_details', 'Rosy undertones', 'Rosy undertone')):
                values = tags.get(source)
                if isinstance(values, list) and old in values:
                    values = [v for v in values if v != old]
                    if values: tags[source] = values
                    else: tags.pop(source, None)
                    if new not in dest: dest.append(new)
            if dest: tags['skin_undertone'] = dest
    group = state.get('group_race_skin')
    if not isinstance(group, dict): return
    slots = group.get('slots')
    records = list(slots.values()) if isinstance(slots, dict) else []
    records.append(group.get('man_labels'))
    for item in records:
        if not isinstance(item, dict): continue
        undertones = item.get('skin_undertone', [])
        if isinstance(undertones, str): undertones = [undertones] if undertones else []
        if not isinstance(undertones, list): continue
        tone = item.get('skin_tone')
        values = [tone] if isinstance(tone, str) else list(tone) if isinstance(tone, list) else []
        for old, new in (('Olive skin', 'Olive undertone'), ('Golden skin tone', 'Golden undertone')):
            if old in values:
                values = [value for value in values if value != old]
                if new not in undertones: undertones.append(new)
        if values:
            item['skin_tone'] = values if isinstance(tone, list) else values[0]
        else: item.pop('skin_tone', None)
        if undertones: item['skin_undertone'] = undertones
        else: item.pop('skin_undertone', None)
    counts = group.get('counts')
    if isinstance(counts, dict) and isinstance(counts.get('skin_tone'), dict):
        tones = counts['skin_tone']
        dest = counts.get('skin_undertone')
        if dest is None or isinstance(dest, dict):
            for old, new in (('Olive skin', 'Olive undertone'), ('Golden skin tone', 'Golden undertone')):
                if old not in tones: continue
                dest = counts.setdefault('skin_undertone', {})
                if new not in dest or dest[new] == tones[old]:
                    dest[new] = tones.pop(old)
            if not tones: counts.pop('skin_tone', None)


def undertone_words(values):
    values = [v for v in BY_ID['skin_undertone']['options'] if v in values]
    return [v.removesuffix(' undertone').lower() for v in values]


def undertone_phrase(values, as_undertone):
    words = undertone_words(values)
    if not words: return ''
    if as_undertone:
        return (('an ' if words[0][0] in 'aeiou' else 'a ') if len(words) == 1 else '') + join_descriptions(words) + (' undertone' if len(words) == 1 else ' undertones')
    return join_descriptions([word + ' skin tone' for word in words])


def skin_description(tones, details, has_race, undertones=()):
    """Combine compatible skin tags without assigning image-wide tags to group slots."""
    tones = [tone for tone in BY_ID['skin_tone']['options'] if tone in tones]
    details = [value for value in BY_ID['skin_details']['options'] if value in details and value != 'Fine body hair']
    adjectives = [SKIN_ADJECTIVES[value] for value in details if value in SKIN_ADJECTIVES]
    lathered = 'Lathered in oil' in details
    # Tanning can describe the same skin as one explicit base colour.
    base_tones = [tone for tone in tones if tone != 'Tanned skin']
    combined_tan = 'Tanned skin' in tones and len(base_tones) == 1 and base_tones[0] in ('Pale skin', 'Fair skin', 'Orange skin tone', 'Light brown skin', 'Dark brown skin', 'Black skin')
    if combined_tan:
        adjectives.append('tanned')
        tones = base_tones
    # Old records may contain multiple base tones. Preserve all explicitly rather
    # than guessing which tone the image-wide modifiers should attach to.
    if len(tones) > 1 or (tones and tones[0] not in SKIN_TONE_ADJECTIVES):
        parts = [group_skin_tone_phrase(tone) for tone in tones]
        if adjectives or lathered:
            detail = (join_descriptions(adjectives) + ' ' if adjectives else '') + 'skin'
            if lathered: detail += ' lathered in oil'
            parts.append(detail)
    elif adjectives or lathered:
        words = join_descriptions(adjectives)
        base = SKIN_TONE_ADJECTIVES.get(tones[0]) if tones else None
        if base: words = (words + ' ' if words else '') + base
        phrase = (words + ' ' if words else '') + 'skin'
        if lathered: phrase += ' lathered in oil'
        parts = [phrase]
    elif tones:
        phrase = group_skin_tone_phrase(tones[0])
        if not has_race and phrase.startswith(('a ', 'an ')): phrase = phrase.split(' ', 1)[1]
        parts = [phrase]
    else:
        parts = []
    parts.extend(SKIN_DETAIL_CAPTIONS.get(value, value.lower()) for value in details
                 if value not in SKIN_ADJECTIVES and value != 'Lathered in oil')
    tint = undertone_phrase(undertones, bool(tones) or has_race)
    if tint:
        if tones and len(tones) == 1:
            parts[0] += ' with ' + tint
        elif not tones and not has_race:
            parts.extend(word + ' skin tone' for word in undertone_words(undertones))
        else:
            parts.append(tint)
    return join_descriptions(parts)


HAIR_SIDE_MODIFIERS = {'Side fade': 'a side fade', 'Shaven sides': 'shaven sides'}
HAIR_SIDE_TARGETS = {
    'Pompadour', 'Pixie cut', 'Slicked back pixie', 'Side swept pixie', 'Permed hair', 'Permed wavy', 'Permed curly', 'Permed coily',
    'Braids', 'Box braids', 'Cornrows', 'Locs', 'Twists', 'Bun', 'Single top bun',
    'Double top buns', 'Afro puffs', 'Half-up hair', 'Plaits', 'Pigtails', 'Tied up hair', 'Tied back hair',
    'Scraped back hair', 'Side ponytail', 'Back ponytail', 'Top ponytail',
}


def append_hair_sides(text, modifiers):
    """Combine explicit sides with an existing style without repeating 'with'."""
    if not modifiers: return text
    if ' with ' in text:
        base, existing = text.rsplit(' with ', 1)
        return base + ' with ' + join_descriptions([existing, *modifiers])
    return text + ' with ' + join_descriptions(modifiers)


def _compose_hair_styles(values, patterns=()):
    """Return hair-style captions and any sides to attach to an unambiguous Afro."""
    values = values if isinstance(values, list) else []
    patterns = patterns if isinstance(patterns, list) else []
    options = BY_ID['hair_style']['options']
    chosen = set(value for value in values if value in options)
    side_top = {'Side ponytail', 'Top ponytail'} <= chosen
    ponytails = [v for v in ('Side ponytail', 'Back ponytail', 'Top ponytail') if v in chosen and not (side_top and v == 'Top ponytail')]
    bang_targets = len(ponytails) + ('Pigtails' in chosen) + ('Pompadour' in chosen)
    has_bangs_target = 'Bangs' in chosen and bang_targets == 1
    # These hairstyles can also be scraped back or plaited; do not guess
    # which one a modifier belongs to when multiple candidates are present.
    other_styles = {'Bun', 'Single top bun', 'Double top buns', 'Afro puffs', 'Half-up hair', 'Pompadour', 'Pixie cut', 'Slicked back pixie', 'Side swept pixie'}
    unambiguous_target = bang_targets == 1 and not (chosen & other_styles)
    plaited_ponytail = 'Plaits' in chosen and unambiguous_target and len(ponytails) == 1
    plaited_pigtails = 'Plaits' in chosen and unambiguous_target and 'Pigtails' in chosen
    scraped_ponytail = 'Scraped back hair' in chosen and unambiguous_target and len(ponytails) == 1
    ponytail_names = {
        'Back ponytail': 'ponytail',
        'Side ponytail': 'side ponytail',
        'Top ponytail': 'top ponytail',
        'High side ponytail': 'high side ponytail',
    }
    result, sources = [], []
    for value in options:
        if value not in chosen: continue
        source = value
        if value == 'Bangs' and has_bangs_target: continue
        if value == 'Plaits' and (plaited_pigtails or plaited_ponytail): continue
        if value == 'Scraped back hair' and scraped_ponytail: continue
        if value == 'Top ponytail' and side_top: continue
        if value == 'Pigtails' and plaited_pigtails: value = 'Plaited pigtails'
        if value == 'Side ponytail' and side_top: value = 'High side ponytail'
        is_ponytail = value in ponytail_names
        if is_ponytail and (plaited_ponytail or scraped_ponytail):
            name = ponytail_names[value]
            # Preserve the explicit back location if only Plaits is added.
            if value == 'Back ponytail' and not scraped_ponytail: name = 'back ponytail'
            if plaited_ponytail: name = 'plaited ' + name
            value = ('Hair scraped back into a ' if scraped_ponytail else '') + name
            if not scraped_ponytail: value = value[0].upper() + value[1:]
        if has_bangs_target and (value in ('Pigtails', 'Plaited pigtails', 'Pompadour') or is_ponytail):
            value += ' with bangs'
        result.append(value)
        sources.append(source)
    sides = [HAIR_SIDE_MODIFIERS[label] for label in HAIR_SIDE_MODIFIERS if label in chosen]
    targets = [index for index, source in enumerate(sources) if source in HAIR_SIDE_TARGETS]
    afro = 'Afro' in patterns
    if sides and len(targets) + afro == 1:
        if targets:
            index = targets[0]
            result[index] = append_hair_sides(result[index], sides)
        result = [text for text, source in zip(result, sources) if source not in HAIR_SIDE_MODIFIERS]
        return result, sides if afro else []
    return result, []


def hair_style_captions(values):
    """Compile hair styles without changing the input labels."""
    return _compose_hair_styles(values)[0]


def upturned_breast_size_caption(labels):
    """Compose a single explicit bare-breast size and upturned modifier."""
    sizes = labels.get('breasts', [])
    modifiers = labels.get('breast_modifiers', [])
    if not isinstance(sizes, list) or not isinstance(modifiers, list) or 'Upturned breasts' not in modifiers:
        return None
    selected = [size for size in BY_ID['breasts']['options'] if size in sizes]
    if len(selected) != 1 or selected[0] == 'Flat-chested':
        return None
    return selected[0].removesuffix(' breasts') + ' upturned breasts'


def breast_caption(labels):
    """Compose compatible explicit bare-chest tags, without changing them.

    A None result leaves the original per-section captions in place when
    legacy single-choice values or opposing spacing tags are ambiguous.
    """
    groups = ('breasts', 'breast_quality', 'breast_shape', 'breast_modifiers', 'nipple_areola')
    chosen = {}
    for group in groups:
        values = labels.get(group, [])
        values = values if isinstance(values, list) else []
        chosen[group] = [label for label in BY_ID[group]['options'] if label in values]
    if any(len(chosen[group]) > 1 for group in ('breasts', 'breast_quality', 'breast_shape')):
        return None
    modifiers = chosen['breast_modifiers']
    if 'Close-set breasts' in modifiers and 'Side-set breasts' in modifiers:
        return None
    breast_parts = [*chosen['breasts'], *chosen['breast_quality'], *chosen['breast_shape'], *modifiers]
    if not breast_parts: return None  # Nipple/areola labels are not themselves a breast-size choice.
    if 'Flat-chested' in breast_parts and len(breast_parts) > 1:
        return None
    if len(breast_parts) == 1:
        phrase = breast_parts[0]
    else:
        shape = {'Teardrop breasts': 'teardrop-shaped'}.get(chosen['breast_shape'][0], None) if chosen['breast_shape'] else None
        adjectives = []
        for group in ('breast_quality', 'breasts', 'breast_shape', 'breast_modifiers'):
            for label in chosen[group]:
                adjectives.append(shape if group == 'breast_shape' and shape else label.removesuffix(' breasts').lower())
        phrase = ' '.join(adjectives) + ' breasts'
        phrase = phrase[0].upper() + phrase[1:]
    details = chosen['nipple_areola']
    if details:
        # Nipples/areolas are separate anatomy; retain each explicitly selected
        # detail and explicit piercing side rather than merging adjectives.
        piercing = {'Upper nipple pierced': 'the upper nipple pierced',
                    'Lower nipple pierced': 'the lower nipple pierced',
                    'Near nipple pierced': 'the near nipple pierced',
                    'Far nipple pierced': 'the far nipple pierced',
                    'Left nipple pierced': 'the left nipple pierced',
                    'Right nipple pierced': 'the right nipple pierced'}
        phrase += ' with ' + join_descriptions([piercing.get(detail, detail.lower()) for detail in details])
    return phrase


MAKEUP_GROUPS = ('makeup_base', 'makeup_style', 'makeup_eyes', 'makeup_lips', 'makeup_complexion')
MAKEUP_CAPTIONS = {
    'Natural / invisible makeup': 'Natural-looking makeup',
    'Soft glam': 'Soft glam makeup', 'Full glam': 'Full glam makeup',
    'Heavy / caked-on makeup': 'Heavy, caked-on makeup',
    'Editorial / artistic makeup': 'Editorial / artistic makeup',
    'Stripper glam': 'Stripper glam makeup', 'Porn-star glam': 'Porn-star glam makeup',
}


def apply_makeup_exclusions(tags, field, label):
    """Keep explicit no-makeup and makeup choices consistent for one subject."""
    if field not in MAKEUP_GROUPS: return
    if field == 'makeup_base' and label == 'No makeup':
        for other in MAKEUP_GROUPS[1:]: tags.pop(other, None)
    else:
        base = tags.get('makeup_base')
        if isinstance(base, list) and 'No makeup' in base:
            base = [value for value in base if value != 'No makeup']
            if base: tags['makeup_base'] = base
            else: tags.pop('makeup_base', None)


def makeup_caption(tags):
    """Compose only explicitly selected makeup looks and details."""
    looks, details = [], []
    for field in MAKEUP_GROUPS:
        values = tags.get(field, [])
        if not isinstance(values, list): continue
        for value in BY_ID[field]['options']:
            if value not in values: continue
            text = MAKEUP_CAPTIONS.get(value, value)
            (looks if field in ('makeup_base', 'makeup_style') else details).append(text)
    if not looks: return join_descriptions([details[0]] + [text.lower() for text in details[1:]]) if details else ''
    result = join_descriptions([looks[0]] + [text.lower() for text in looks[1:]])
    if details: result += ' with ' + join_descriptions([text.lower() for text in details])
    return result


LOWER_ANATOMY_FORMS = ('Innie', 'Peeking outie', 'Winged outie', 'Draped outie', 'Knotted outie')
# Darker is listed first so it leads the outer bulb description.
LOWER_ANATOMY_BULBS = ('Darker outer bulbs', 'Slightly darker outer bulbs', 'Moderately darker outer bulbs',
                       'Very dark outer bulbs', 'Flat outer bulbs', 'Closed outer bulbs', 'Parted outer bulbs',
                       'Engorged outer bulbs', 'Slightly engorged outer bulbs',
                       'Moderately engorged outer bulbs', 'Very engorged outer bulbs')


def _front_fit(labels):
    worn = labels.get('clothing', [])
    return isinstance(worn, list) and any(label in worn for label in FRONT_FIT_LABELS)


def wedged_captions(labels, wording):
    """Fold the outer bulb and darkness tags into each wedged sentence."""
    chosen = labels.get('lower_anatomy', [])
    chosen = chosen if isinstance(chosen, list) else []
    bulbs = lower_anatomy_caption(
        {'lower_anatomy': [value for value in chosen if value in LOWER_ANATOMY_BULBS]}, wording)
    bulbs = bulbs[:1].lower() + bulbs[1:]
    ending = f'wedged between {bulbs}' if bulbs else 'wedged, bare on either side'
    return {_fit_label('Wedged', item): f'{item} {ending}' for item in UNDERWEAR}


def lower_anatomy_caption(labels, wording):
    """Describe inner labia, then outer bulbs, never letting their adjectives mix."""
    chosen = labels.get('lower_anatomy', [])
    if not isinstance(chosen, list): return ''
    custom = wording.get('lower_anatomy', {})

    def say(value):
        word = custom.get(value) or value
        return word[:1].lower() + word[1:]

    form = next((say(value) for value in LOWER_ANATOMY_FORMS if value in chosen), '')
    head = ' '.join(filter(None, (say('Two-tone') if 'Two-tone' in chosen else '', form)))
    adjectives = [say(value).removesuffix(' outer bulbs') for value in LOWER_ANATOMY_BULBS if value in chosen]
    bulbs = ', '.join(adjectives) + ' outer bulbs' if adjectives else ''
    if head and bulbs:
        text = head + (' with ' if form else ', ') + bulbs
    else:
        text = head or bulbs
    return text[:1].upper() + text[1:]


def caption_fields(state):
    """Compile explicit manual choices without changing saved annotations."""
    # Loading a workspace migrates legacy labels for editing; compiling an
    # older state directly performs the same conversions on a private copy.
    state = {**state, 'beauty_tags': copy.deepcopy(state.get('beauty_tags')),
             'group_race_skin': copy.deepcopy(state.get('group_race_skin'))}
    migrate_skin_undertones(state)
    migrate_lower_body_labels(state)
    migrate_podgy_label(state)
    migrate_lower_anatomy_labels(state)
    race = state.get('subject_race')
    race = race if race in RACES else None
    labels = state.get('beauty_tags')
    labels = labels if isinstance(labels, dict) else {}
    tones = labels.get('skin_tone', [])
    tones = tones if isinstance(tones, list) else []
    details = labels.get('skin_details', [])
    details = details if isinstance(details, list) else []
    undertones = labels.get('skin_undertone', [])
    undertones = undertones if isinstance(undertones, list) else []
    # Skin tone and undertone belong to phenotype; surface traits such as tattoos
    # and oil belong to Beauty / Appearance, even though they're stored together.
    skin_text = skin_description(tones, [], bool(race), undertones)
    wording = custom_wording()
    if race and skin_text:
        image_race = race + ' with ' + skin_text
    elif race:
        image_race = race
    else:
        image_race = skin_text[:1].upper() + skin_text[1:]
    selected = []
    upturned_size = upturned_breast_size_caption(labels)
    combined_breast = breast_caption(labels)
    breast_groups = ('breasts', 'breast_quality', 'breast_shape', 'breast_modifiers', 'nipple_areola')
    breast_inserted = False
    hair_styles, afro_sides = _compose_hair_styles(labels.get('hair_style'), labels.get('hair_pattern'))
    for group in GROUPS:
        if group['id'] in MAKEUP_GROUPS:
            if group['id'] == MAKEUP_GROUPS[0]:
                caption = makeup_caption(labels)
                if caption: selected.append(caption)
            continue
        if combined_breast and group['id'] in breast_groups:
            if not breast_inserted:
                if combined_breast.startswith('Flat-chested with ') and 'Flat-chested' in selected:
                    selected[selected.index('Flat-chested')] = combined_breast
                elif combined_breast not in selected:
                    selected.append(combined_breast)
                breast_inserted = True
            continue
        if group['id'] == 'breasts' and upturned_size:
            selected.append(upturned_size)
            continue
        if group['id'] == 'lower_anatomy':
            continue  # Has its own caption line.
        if group['id'] == 'pubic_hair_amount':
            caption = pubic_hair_caption(labels)
            if caption: selected.append(caption)
            continue
        if group['id'] in ('pubic_hair_shape', 'pubic_hair_distribution', 'skin_tone', 'skin_undertone', 'clothing'):
            continue
        if group['id'] == 'skin_details':
            chosen = labels.get('skin_details', [])
            if not isinstance(chosen, list): continue
            y_values = state.get("beauty_y", {}) if isinstance(state.get("beauty_y"), dict) else {}
            z_values = state.get("beauty_z", {}) if isinstance(state.get("beauty_z"), dict) else {}
            for value in group['options']:
                if value not in chosen: continue
                caption = wording.get('skin_details', {}).get(value)
                if caption:
                    group_y = y_values.get('skin_details', {})
                    group_z = z_values.get('skin_details', {})
                    y = group_y.get(value, '') if isinstance(group_y, dict) else ''
                    z = group_z.get(value, '') if isinstance(group_z, dict) else ''
                    caption = re.sub(r"(?<![A-Za-z0-9])[YZ](?![A-Za-z0-9])", lambda m: y.strip() if m.group(0) == 'Y' else z.strip(), caption)
                else:
                    caption = SKIN_DETAIL_CAPTIONS.get(value, value)
                if not selected: caption = caption[:1].upper() + caption[1:]
                if caption not in selected: selected.append(caption)
            continue
        values = labels.get(group['id'], [])
        if not isinstance(values, list): continue
        if group['id'] == 'hair_style':
            for value in hair_styles:
                if value not in selected: selected.append(value)
            continue
        afro_helices = group['id'] == 'hair_pattern' and 'Afro' in values and 'Tight helical curls' in values
        for value in group['options']:
            if value not in values or (group['id'] == 'skin_details' and value != 'Fine body hair'):
                continue
            if upturned_size and group['id'] == 'breast_modifiers' and value == 'Upturned breasts':
                continue
            # The more specific tag already includes the generic wave pattern.
            if group['id'] == 'hair_pattern' and value == 'Wavy hair' and 'Wavy hair with tendril ends' in values: continue
            if afro_helices and value == 'Tight helical curls': continue
            if afro_helices and value == 'Afro': value = 'Afro with tight helical curls'
            if group['id'] == 'hair_pattern' and value.startswith('Afro'): value = append_hair_sides(value, afro_sides)
            if value not in selected: selected.append(value)
    wording = custom_wording()
    # "Nice bust" plus a size reads as one phrase, e.g. "Nice medium bust".
    size = next((v for v in ('Small bust', 'Medium bust', 'Full bust', 'Large bust') if v in selected), None)
    if size and 'Nice bust' in selected and not wording.get('bust', {}).get(size) and not wording.get('bust_quality'):
        selected[selected.index(size)] = 'Nice ' + size.lower()
        selected.remove('Nice bust')
    y_values = state.get("beauty_y", {}) if isinstance(state.get("beauty_y"), dict) else {}
    for group_id, overrides in wording.items():
        for original, replacement in overrides.items():
            if group_id == 'skin_details' or original not in selected: continue
            group_y = y_values.get(group_id, {})
            y = group_y.get(original, "") if isinstance(group_y, dict) else ""
            z_values = state.get("beauty_z", {}) if isinstance(state.get("beauty_z"), dict) else {}
            group_z = z_values.get(group_id, {})
            z = group_z.get(original, "") if isinstance(group_z, dict) else ""
            rendered = re.sub(r"(?<![A-Za-z0-9])[YZ](?![A-Za-z0-9])", lambda m: y.strip() if m.group(0) == "Y" else z.strip(), replacement)
            selected[selected.index(original)] = rendered
    group_race, group_skin = group_race_caption(state)
    group_appearance, group_skin_details, group_clothing = group_appearance_caption(state)
    worn = labels.get('clothing')
    built_in = {**CLOTHING_CAPTIONS, **FIT_CAPTIONS, **wedged_captions(labels, wording)}
    clothing = [wording.get('clothing', {}).get(value, built_in.get(value, value))
                for value in BY_ID['clothing']['options']
                if isinstance(worn, list) and value in worn]
    clothing[1:] = [item[:1].lower() + item[1:] for item in clothing[1:]]
    if group_clothing: clothing.append(group_clothing[:1].lower() + group_clothing[1:] if clothing else group_clothing)
    if group_appearance: selected.append(group_appearance[:1].lower() + group_appearance[1:] if selected else group_appearance)
    race_parts = [v for v in (image_race, group_race, group_skin, group_skin_details) if v]
    for i in range(1, len(race_parts)):
        race_parts[i] = race_parts[i][0].lower() + race_parts[i][1:]
    return [('RACE / PHENOTYPE', ', '.join(race_parts) or None),
            ('BEAUTY / APPEARANCE', ', '.join(selected) or None),
            # A front fit means the anatomy is covered, so its own line is withheld.
            ('LOWER ANATOMY DETAIL', None if _front_fit(labels) else lower_anatomy_caption(labels, wording) or None),
            ('CLOTHING', ', '.join(clothing) or None)]

# Group Race & Skin annotations are independent of the original image-wide
# labels. Numeric slots in larger groups are anonymous, not positions.
GROUP_RACE_AXES = {
    'left_right': ('left', 'middle', 'right'),
    'front_back': ('front', 'middle', 'back'),
    'upper_lower': ('upper', 'middle', 'lower'),
}
GROUP_RACE_NAMES = {
    'left': 'the model on the left', 'right': 'the model on the right',
    'middle': 'the model in the middle', 'front': 'the model nearest the camera',
    'back': 'the model farthest from the camera', 'upper': 'the upper model',
    'lower': 'the lower model',
}


def group_race_slots(count):
    if count == 2:
        return ['first', 'last']
    if count == 3:
        return ['first', 'middle', 'last']
    return [str(n) for n in range(1, count + 1)] if isinstance(count, int) and not isinstance(count, bool) and 4 <= count <= 12 else []


def group_skin_tone_phrase(tone):
    """Render the explicit skin-tone labels in group sentences."""
    article = 'an ' if tone == 'Orange skin tone' else 'a ' if tone in ('Warm skin tone', 'Golden skin tone') else ''
    return article + tone.lower()



def group_pair_subject(macro, data, slot, position):
    pair = group.mixed_pair(macro)
    if not pair: return None
    axis = data.get('axis')
    if axis not in GROUP_RACE_AXES: return None
    if pair['axis'] == axis:
        pair_man_slot = 'first' if pair['man'] == GROUP_RACE_AXES[axis][0] else 'last'
        if data.get('man') in ('first', 'last') and data['man'] != pair_man_slot: return None
    elif data.get('man') in ('first', 'last'):
        pair_man_slot = data['man']
    else:
        return None
    return 'the man' if slot == pair_man_slot else 'the woman'


def group_slot_subject(macro, data, slot, position, man):
    if macro.get('_pair_conflict'):
        return GROUP_RACE_NAMES[position]
    pair = group.mixed_pair(macro)
    if pair and pair['axis'] == data.get('axis'):
        expected = 'first' if pair['man'] == GROUP_RACE_AXES[pair['axis']][0] else 'last'
        if data.get('man') in ('first', 'last') and data['man'] != expected:
            return GROUP_RACE_NAMES[position]
    return group_pair_subject(macro, data, slot, position) or ('the man' if slot == man else GROUP_RACE_NAMES[position])

def skin_values(value):
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [tone for tone in values if tone in BY_ID['skin_tone']['options']]


def group_person_skin(tone, details, has_race, undertone):
    tones = skin_values(tone)
    undertones = [undertone] if isinstance(undertone, str) else undertone if isinstance(undertone, list) else []
    result = skin_description(tones, details, has_race, undertones)
    if not has_race and not any(v != 'Fine body hair' for v in details):
        if tones == ['Warm skin tone'] and result.startswith('warm skin tone'): result = 'a ' + result
        if tones == ['Orange skin tone'] and result.startswith('orange skin tone'): result = 'an ' + result
    return result


def group_race_caption(state):
    data = state.get('group_race_skin')
    macro = group.pair_macro_for_state(state)
    if not state.get('group_mode') or not isinstance(data, dict) or not isinstance(macro, dict):
        return None, None
    count = macro.get('count')
    slots = group_race_slots(count)
    if not slots or data.get('count') != count or data.get('axis') not in GROUP_RACE_AXES or not isinstance(data.get('slots'), dict):
        return None, None
    axis = data['axis']
    positions = GROUP_RACE_AXES[axis]
    positions = [positions[0], positions[-1]] if count == 2 else positions
    man = data.get('man')
    if 'man' not in data and count <= 3:
        male = macro.get('male_positions')
        if isinstance(male, dict) and male.get('axis') == axis and isinstance(male.get('positions'), list) and len(male['positions']) == 1:
            pos = male['positions'][0]
            if pos in positions:
                man = slots[positions.index(pos)]
    races, tones = [], []
    if count <= 3:
        for slot, pos in zip(slots, positions):
            item = data['slots'].get(slot, {})
            if not isinstance(item, dict): continue
            subject = group_slot_subject(macro, data, slot, pos, man)
            race, tone, undertone = item.get('race'), item.get('skin_tone'), item.get('skin_undertone')
            beauty = item.get('beauty_tags') if isinstance(item.get('beauty_tags'), dict) else {}
            skin_details = beauty.get('skin_details') if isinstance(beauty.get('skin_details'), list) else []
            skin = group_person_skin(tone, skin_details, race in RACES, undertone)
            details = [skin] if skin else []
            if race in RACES:
                races.append(f'{subject} is {race}' + (f' with {join_descriptions(details)}' if details else ''))
            elif details:
                races.append(f'{subject} has {join_descriptions(details)}')
    else:
        counts = data.get('counts') if isinstance(data.get('counts'), dict) else {}
        male = data.get('man_labels') if isinstance(data.get('man_labels'), dict) else {}
        male_tags = male.get('beauty_tags') if isinstance(male.get('beauty_tags'), dict) else {}
        male_details = male_tags.get('skin_details') if isinstance(male_tags.get('skin_details'), list) else []
        male_race = male.get('race') if male.get('race') in RACES else None
        male_skin = group_person_skin(male.get('skin_tone'), male_details, bool(male_race), male.get('skin_undertone'))
        male_tones = skin_values(male.get('skin_tone'))
        for field, options, output, verb in [('race', RACES, races, 'are'), ('skin_tone', BY_ID['skin_tone']['options'], tones, 'have'), ('skin_undertone', BY_ID['skin_undertone']['options'], tones, 'have')]:
            values = counts.get(field) if isinstance(counts.get(field), dict) else {}
            for value in options:
                n = values.get(value)
                if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= count:
                    subject = 'one model' if n == 1 else f'{n} models'
                    phrase = value if field == 'race' else (undertone_phrase([value], False) if field == 'skin_undertone' else 'olive skin tone' if value == 'Olive skin' else group_skin_tone_phrase(value))
                    output.append(f'{subject} {"is" if n == 1 and field == "race" else "has" if n == 1 else verb} {phrase}')
            if field == 'race' and male_race:
                output.append(f'the man is {male_race}' + (f' with {male_skin}' if male_skin else ''))
            elif field == 'skin_tone' and not male_race and male_tones and male_skin:
                output.append(f'the man has {male_skin}')
            elif field == 'skin_undertone' and not male_race and not male_tones and male_skin:
                output.append(f'the man has {male_skin}')
    def text(parts):
        value = ', '.join(parts)
        return value[0].upper() + value[1:] if value else None
    return text(races), text(tones)


def group_appearance_caption(state):
    """Compile only explicitly assigned per-model appearance; counts stay anonymous."""
    state = {**state, "group_race_skin": copy.deepcopy(state.get("group_race_skin"))}
    migrate_podgy_label(state)
    migrate_lower_anatomy_labels(state)
    data, macro = state.get('group_race_skin'), group.pair_macro_for_state(state)
    if not state.get('group_mode') or not isinstance(data, dict) or not isinstance(macro, dict): return None, None, None
    count = macro.get('count'); slots = group_race_slots(count)
    axis = data.get('axis')
    if not slots or data.get('count') != count or axis not in GROUP_RACE_AXES or not isinstance(data.get('slots'), dict): return None, None, None
    appearance_parts, skin_parts, clothing_parts = [], [], []
    positions = GROUP_RACE_AXES[axis]
    positions = [positions[0], positions[-1]] if count == 2 else positions
    man = data.get('man')
    if 'man' not in data and count <= 3:
        male = macro.get('male_positions')
        if isinstance(male, dict) and male.get('axis') == axis and isinstance(male.get('positions'), list) and len(male['positions']) == 1 and male['positions'][0] in positions:
            man = slots[positions.index(male['positions'][0])]
    def add_person(subject, item, include_skin):
        tags = item.get('beauty_tags') if isinstance(item, dict) else None
        if not isinstance(tags, dict): return
        fields = dict(caption_fields({'beauty_tags': tags}))
        # Group captions keep each person's details together.
        person = ', '.join(filter(None, (fields.get('BEAUTY / APPEARANCE'), fields.get('LOWER ANATOMY DETAIL'))))
        if person:
            appearance_parts.append(f"{subject}: {person}")
        if fields.get('CLOTHING'): clothing_parts.append(f"{subject}: {fields['CLOTHING']}")
        if include_skin and fields.get('RACE / PHENOTYPE'):
            skin_parts.append(f"{subject} has {fields['RACE / PHENOTYPE'].lower()}")
    if count <= 3:
        for slot, pos in zip(slots, positions):
            subject = group_slot_subject(macro, data, slot, pos, man)
            add_person(subject, data['slots'].get(slot, {}), False)
    else:
        counts = data.get('beauty_counts') if isinstance(data.get('beauty_counts'), dict) else {}
        for spec in GROUPS:
            values = counts.get(spec['id'])
            if not isinstance(values, dict): continue
            for label in spec['options']:
                n = values.get(label)
                if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= count: continue
                subject = 'one model' if n == 1 else f'{n} models'
                fields = dict(caption_fields({'beauty_tags': {spec['id']: [label]}}))
                person = fields.get('BEAUTY / APPEARANCE') or fields.get('LOWER ANATOMY DETAIL')
                if person: appearance_parts.append(f"{subject}: {person}")
                if fields.get('CLOTHING'): clothing_parts.append(f"{subject}: {fields['CLOTHING']}")
                if fields.get('RACE / PHENOTYPE'): skin_parts.append(f"{subject} {'has' if n == 1 else 'have'} {fields['RACE / PHENOTYPE'].lower()}")
        add_person('the man', data.get('man_labels', {}), False)
    def text(parts):
        value = ', '.join(parts)
        return value[:1].upper() + value[1:] if value else None
    return text(appearance_parts), text(skin_parts), text(clothing_parts)
