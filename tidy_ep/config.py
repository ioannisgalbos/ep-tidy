"""User settings for tidy-ep (shared by the GUI and the command line).

Stored in ~/.config/tidy-ep/config.json (or $TIDY_EP_CONFIG_DIR/config.json). The file is
created with permissions 0600 because it may hold your Discogs token or AcoustID API key.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import List, Tuple

from .formats import FormatSpec, PRESETS, parse_hierarchy, hierarchy_text, DEFAULT_RELEASE_FORMAT, DEFAULT_TRACK_FORMAT
from .metadata import MetadataOptions, DEFAULT_TAG_FIELDS, TAG_FIELDS, PROVIDERS

DEFAULT_SKIP = ["_INBOX", "_processed"]
# how images and the release info file inside a release folder are named
ARTWORK_NAMINGS = {
    "release": "Release name, like your own folders ('<release> front.jpg', '<release> back.jpg', '<release> info.txt')",
    "short": "Short player names (cover.jpg, back.jpg, artwork-02.jpg, info.txt) for Jellyfin / Plex",
}
MODES = {"inplace": "Organise in place (inside the music folder itself)",
         "copy": "Copy into a target folder (originals untouched)",
         "move": "Move into a target folder"}


def config_dir() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("TIDY_EP_CONFIG_DIR") or "~/.config/tidy-ep"))


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


@dataclass
class Settings:
    source: str = "~/Music"
    target: str = ""
    mode: str = "inplace"
    skip: List[str] = field(default_factory=lambda: list(DEFAULT_SKIP))
    preset: str = "label"
    hierarchy: str = "<label>"
    release_format: str = DEFAULT_RELEASE_FORMAT
    track_format: str = DEFAULT_TRACK_FORMAT
    lowercase: bool = False
    write_tags: bool = True
    clean_junk: bool = False
    keep_only_essential: bool = False       # remove everything but audio, release images and info .txt
    artwork_naming: str = "release"         # release | short (see ARTWORK_NAMINGS)
    metadata_enabled: bool = False
    provider: str = "both"
    discogs_token: str = ""
    acoustid_enabled: bool = False          # identify untagged / missing-detail releases by audio fingerprint
    acoustid_api_key: str = ""
    fetch_tags: bool = True
    tag_fields: List[str] = field(default_factory=lambda: list(DEFAULT_TAG_FIELDS))
    overwrite_tags: bool = False
    fetch_cover: bool = True
    extra_images: bool = False
    write_info: bool = True
    update_check_frequency: str = "weekly"  # daily | weekly | monthly | never
    last_update_check: float = 0.0          # unix time of the last successful check (0 = never)

    # -------------------------------------------------------------- conversion
    def formats(self) -> FormatSpec:
        return FormatSpec(parse_hierarchy(self.hierarchy), self.release_format, self.track_format, self.lowercase)

    def metadata(self) -> MetadataOptions:
        token = self.discogs_token or os.environ.get("DISCOGS_TOKEN", "")
        return MetadataOptions(enabled=self.metadata_enabled, provider=self.provider if self.provider in PROVIDERS else "both",
                               discogs_token=token, fetch_tags=self.fetch_tags,
                               tag_fields=tuple(f for f in self.tag_fields if f in TAG_FIELDS),
                               overwrite_tags=self.overwrite_tags, fetch_cover=self.fetch_cover,
                               extra_images=self.extra_images, write_info=self.write_info,
                               acoustid_enabled=self.acoustid_enabled,
                               acoustid_api_key=self.acoustid_key()[0])

    def acoustid_key(self) -> Tuple[str, str]:
        """The AcoustID application key in effect and its source ("cli", "env", "config" or "default").

        A --acoustid-key given on the command line is kept apart from the saved key (in the transient
        attribute _acoustid_key_cli, never written to config.json) so it can take precedence over the
        environment variable without being confused with a saved key.
        """
        from .acoustid import resolve_api_key
        return resolve_api_key(getattr(self, "_acoustid_key_cli", None), self.acoustid_api_key)

    def apply_preset(self, key: str) -> None:
        p = PRESETS[key]
        self.preset = key
        self.hierarchy = hierarchy_text(list(p.hierarchy))
        self.release_format = p.release_format
        self.track_format = p.track_format

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k) and not k.startswith("_"):
                default = getattr(s, k)
                if isinstance(default, bool):
                    v = bool(v)
                elif isinstance(default, list):
                    v = [str(x) for x in v] if isinstance(v, (list, tuple)) else [x.strip() for x in str(v).split(",") if x.strip()]
                elif isinstance(default, str):
                    v = "" if v is None else str(v)
                elif isinstance(default, float):
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        v = default
                setattr(s, k, v)
        from .updates import normalize_frequency
        s.update_check_frequency = normalize_frequency(s.update_check_frequency)
        if s.last_update_check < 0:
            s.last_update_check = 0.0
        if s.mode not in MODES:
            s.mode = "inplace"
        if s.artwork_naming not in ARTWORK_NAMINGS:
            s.artwork_naming = "release"
        return s

    def public_dict(self) -> dict:
        """For --show-config: the token is masked."""
        d = self.to_dict()
        if d.get("discogs_token"):
            d["discogs_token"] = "*** (set)"
        key, source = self.acoustid_key()
        if source == "default":
            d["acoustid_api_key"] = "(built-in default)"
        elif source == "env":
            d["acoustid_api_key"] = "*** (set by ACOUSTID_API_KEY)"
        elif source == "cli":
            d["acoustid_api_key"] = "*** (set by --acoustid-key)"
        else:
            d["acoustid_api_key"] = "*** (set)"
        return d


def load(path: str = "") -> Settings:
    path = path or config_path()
    try:
        with open(path) as fh:
            return Settings.from_dict(json.load(fh))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError):
        return Settings()


def save(s: Settings, path: str = "") -> str:
    """Write the settings atomically with 0600 permissions."""
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(s.to_dict(), fh, indent=2, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return path
