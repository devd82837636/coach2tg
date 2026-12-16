from .classplus import ClassplusExtractor, SITES
from .pw import PWExtractor
from .generic import GenericExtractor
from .base import ExtractError, MediaItem

_INSTANCES = [ClassplusExtractor(s) for s in SITES] + [PWExtractor()]


def get_extractor(url):
    for ex in _INSTANCES:
        if ex.matches(url):
            return ex
    return GenericExtractor()


def by_name(name):
    for ex in _INSTANCES:
        if ex.name == name:
            return ex
    return None


def site_list():
    return [(ex.name, ex.site.replace("_", " ").title()) for ex in _INSTANCES]
