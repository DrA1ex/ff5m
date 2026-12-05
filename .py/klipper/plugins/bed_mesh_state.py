## Active Klipper bed mesh state.
##
## This file may be distributed under the terms of the GNU GPLv3 license


def restore_active_mesh(bed_mesh, mesh, profile_name):
    if bed_mesh is None:
        return
    # Klipper publishes pmgr.current_profile when set_mesh() updates status.
    # Reuse the exact mesh, including unsaved meshes and lookup offsets.
    bed_mesh.pmgr.current_profile = (profile_name or "") if mesh is not None else ""
    bed_mesh.set_mesh(mesh)
