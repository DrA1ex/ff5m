## Named Quick groups can appear in user.cfg even without a Feather display.
## This file may be distributed under the terms of the GNU GPLv3 license.


def load_config_prefix(config):
    # Claim only this optional section for Klipper's unused-option check. The
    # active Feather loader validates every field and skips the group on error.
    return {name: config.get(name) for name in config.get_prefix_options("")}


load_config = load_config_prefix
