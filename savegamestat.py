import json
import os
from datetime import datetime


class SaveHandler:
    """Reads and writes saves as JSON text files.  What goes in them is up to Party.to_dict() and from_dict()."""
    EXTENSION = '.json'

    def __init__(self, base_directory: str = "data"):
        self.base_directory = base_directory
        os.makedirs(self.base_directory, exist_ok=True)     # Create the directory if it doesn't exist

    def _path(self, name: str) -> str:
        if not name or name != os.path.basename(name) or any(character in name for character in '\\/:'):
            raise ValueError(f"{name!r} can't be a save name")      # it must stay inside the save folder
        return os.path.join(self.base_directory, name + self.EXTENSION)

    def save(self, data: dict, name: str) -> bool:
        path = self._path(name)
        unfinished = path + '.tmp'                          # so a failed save can't damage the one it replaces
        try:
            with open(unfinished, 'w', encoding='utf-8') as file:
                json.dump(data, file, ensure_ascii=False, allow_nan=False, indent=1)
            os.replace(unfinished, path)
            return True
        except Exception as e:
            print(f"Error saving file: {str(e)}")
            if os.path.exists(unfinished):
                os.remove(unfinished)
            return False

    def load(self, name: str) -> dict:                      # FileNotFoundError if missing, ValueError if it isn't JSON
        with open(self._path(name), encoding='utf-8') as file:
            return json.load(file)

    def list_files(self) -> dict:       # generates a dictionary of the format {"fileName": "Feb 3, 2025, 1:19 AM",...}
        try:
            file_dict = {}
            for file in os.listdir(self.base_directory):
                if file.endswith(self.EXTENSION):
                    mod_time = os.path.getmtime(os.path.join(self.base_directory, file))
                    timestamp = datetime.fromtimestamp(mod_time).strftime("%b %d, %Y\n%I:%M %p").replace(" 0", " ")
                    file_dict[file[:-len(self.EXTENSION)]] = timestamp
            return dict(sorted(file_dict.items()))
        except Exception as e:
            print(f"Error listing files: {str(e)}")
            return {}

    def delete(self, name: str) -> bool:
        path = self._path(name)
        if not os.path.exists(path):
            print(f"File {name} does not exist")
            return False
        try:
            os.remove(path)
            print(f"Successfully deleted {name}")
            return True
        except Exception as e:
            print(f"Error deleting file: {str(e)}")
            return False
