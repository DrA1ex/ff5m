## Independent Quick contributions; selection of installed packages belongs to the overlay.
## This file may be distributed under the terms of the GNU GPLv3 license.

import configparser
import logging
import re
from pathlib import Path


PLUGIN_MANIFEST = Path("/opt/config/mod_data/plugins.cfg")


def group_sources(config, manifest=None):
    for section in config.get_prefix_sections("feather_quick"):
        name = section.get_name()
        if name.partition(" ")[0] != "feather_quick":
            continue
        yield "printer configuration", name, {key: section.get(key) for key in section.get_prefix_options("")}

    manifest = PLUGIN_MANIFEST if manifest is None else manifest
    selected = configparser.RawConfigParser()
    try:
        if manifest.is_symlink() or (manifest.parent / "plugins").is_symlink():
            return
        with manifest.open(encoding="utf-8") as stream:
            selected.read_file(stream)
    except FileNotFoundError:
        return  # No packages installed.
    except (OSError, UnicodeError, configparser.Error) as exc:
        logging.warning("QUICK: skipping package manifest %s: %s", manifest, exc)
        return
    # The overlay owns package selection. Never follow includes or scan plugins/.
    for heading in selected.sections():
        if not heading.startswith("include "):
            continue
        config_path = Path(heading[len("include "):])
        package = config_path.parent
        if (config_path.name != "config.cfg" or package.parent != manifest.parent / "plugins"
                or not re.fullmatch(r"[a-zA-Z0-9_-]+", package.name)):
            continue
        path = package / "quick.cfg"
        try:
            if (package.is_symlink() or config_path.is_symlink() or not config_path.is_file()
                    or path.is_symlink() or not path.is_file()):
                continue
            # DEFAULT is not inherited: each section is a separate contribution.
            parser = configparser.RawConfigParser(default_section=None, inline_comment_prefixes=(";", "#"))
            with path.open(encoding="utf-8") as stream:
                parser.read_file(stream, source=str(path))
        except (OSError, UnicodeError, configparser.Error) as exc:
            logging.warning("QUICK: skipping %s: %s", path, exc)
            continue
        sections = parser.sections()
        if sections and not any(name.partition(" ")[0] == "feather_quick" for name in sections):
            logging.info("QUICK: ignoring %s: no [feather_quick <id>] sections", path)
            continue
        for name in sections:
            yield path, name, dict(parser.items(name))
