from .ffmpeg import FfmpegRecipe
from .icecast2 import IcecastRecipe
from .mediamtx import MediaMtxRecipe
from .kiosk_cog import KioskRecipe
from .decklink_tools import DecklinkToolsRecipe
from .pipewire import PipeWireRecipe

_RECIPE_CLASSES = {
    'ffmpeg': FfmpegRecipe,
    'icecast2': IcecastRecipe,
    'mediamtx': MediaMtxRecipe,
    'kiosk_cog': KioskRecipe,
    'decklink_tools': DecklinkToolsRecipe,
    'pipewire': PipeWireRecipe,
}


def get_recipe(software_type: str, builds_root: str, runner=None):
    """Retorna una instancia de la receta correspondiente al software_type."""
    recipe_class = _RECIPE_CLASSES.get(software_type, FfmpegRecipe)
    return recipe_class(builds_root, runner)


def get_recipe_version(software_type: str) -> str | None:
    """Retorna la versión actual definida en la receta de software."""
    recipe_class = _RECIPE_CLASSES.get(software_type)
    if recipe_class and hasattr(recipe_class, 'VERSION'):
        return getattr(recipe_class, 'VERSION')
    return None


def get_recipe_revision(software_type: str) -> int:
    """Retorna la revisión entera de receta definida en la receta de software (por defecto 1)."""
    recipe_class = _RECIPE_CLASSES.get(software_type)
    if recipe_class and hasattr(recipe_class, 'RECIPE_REVISION'):
        try:
            return int(getattr(recipe_class, 'RECIPE_REVISION'))
        except (TypeError, ValueError):
            return 1
    return 1

