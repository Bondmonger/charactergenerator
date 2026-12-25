"""First web page: a small FastAPI server that runs on your own computer.

To start it, run this file (right-click > Run in PyCharm, or "python webapp.py"), then open
http://127.0.0.1:8000 in a browser.  To stop it, press the red Stop button in PyCharm or Ctrl+C.

There are no game rules here.  Characters come from gameservices.generate_character(), the same
function the desktop app uses, and character_sheet() only copies out what the page displays.
"""

import os
import threading

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

import gameservices
import psionics
from generationconfig import DEFAULT_OA_LABEL, LEVEL_OPTIONS, OA_BLEND_OPTIONS, GenerationConfig

PAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'webpage.html')

app = FastAPI(title="1E AD&D Character Generator")

# The OA blend is one shared value inside selectclass, and the server can handle several requests at
# once.  The lock keeps one request from changing the blend while another is mid-generation.
_generation_lock = threading.Lock()


class GenerationSettings(BaseModel):                    # what the page sends when Generate is clicked
    level: int = Field(default=1, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])
    oa_blend: str = DEFAULT_OA_LABEL
    dual_class: bool = True

    @field_validator('oa_blend')
    @classmethod
    def known_blend(cls, label):
        if label not in OA_BLEND_OPTIONS:
            raise ValueError(f"must be one of {', '.join(OA_BLEND_OPTIONS)}")
        return label


def character_sheet(char):
    """Return a character's display values as plain data, ready to send as JSON.

    For display only: this is NOT the save format, and it leaves out internals such as dual_class
    and hp_history.  0-level characters have no display_level or next_level."""
    next_level = getattr(char, 'next_level', None)
    abilities = [{'name': 'Str', 'score': char.display_strength()}]
    for name in ('Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com'):
        abilities.append({'name': name, 'score': str(char.attributes[name])})
    return {
        'name': char.character_name,
        'level': getattr(char, 'display_level', '0'),
        'race': char.race,
        'character_class': char.display_class,
        'gender': char.gender,
        'alignment': char.alignment,
        'age': char.age[0],
        'age_category': char.age[1],
        'height_inches': char.size[0],
        'weight_lbs': char.size[1],
        'hp': char.hp,
        'ac': 10 + char.calculate_ac(),
        'thac0': 20 + char.calculate_thaco(),
        'damage_bonus': int(char.str_damage_bonus()),
        'movement': char.class_movement(),
        'psionics': psionics.display_strength(char),
        'xp': char.xp,
        'xp_to_next_level': None if next_level is None else int(next_level[0]) - char.xp,
        'next_level_class': None if next_level is None else next_level[1],
        'abilities': abilities,
    }


@app.get('/', include_in_schema=False)
def page():
    return FileResponse(PAGE_PATH)


@app.get('/api/options')
def options():                                          # fills the page's dropdowns
    return {'levels': LEVEL_OPTIONS, 'oa_blends': list(OA_BLEND_OPTIONS), 'default_oa_blend': DEFAULT_OA_LABEL}


@app.post('/api/generate-character')
def generate_character(settings: GenerationSettings):
    config = GenerationConfig()
    config.set_level(settings.level)
    config.dual_class_enabled = settings.dual_class
    with _generation_lock:
        config.set_oa_blend_label(settings.oa_blend)
        char = gameservices.generate_character(config, event_bus=None)
    return character_sheet(char)


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8000)       # 127.0.0.1 = reachable from this computer only
