# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import bpy
from bpy.types import Operator


class NODE_OT_add_manga_pipeline(Operator):
    """Spawn and wire Tone Levels -> Ink Line Art -> Screentone & Ink -> Panel Border"""

    bl_idname = "node.add_manga_pipeline"
    bl_label = "Add Manga Pipeline"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return (
            space is not None
            and space.type == 'NODE_EDITOR'
            and space.tree_type == 'CompositorNodeTree'
            and space.edit_tree is not None
        )

    def execute(self, context):
        tree = context.space_data.edit_tree
        for node in tree.nodes:
            node.select = False

        cursor = getattr(context.space_data, "cursor_location", (0.0, 0.0))
        x0, y0 = float(cursor[0]), float(cursor[1])

        levels = tree.nodes.new("CompositorNodeMangaLevels")
        levels.location = (x0, y0)
        levels.select = True

        lineart = tree.nodes.new("CompositorNodeMangaLineArt")
        lineart.location = (x0 + 260.0, y0 - 220.0)
        lineart.select = True

        finish = tree.nodes.new("CompositorNodeMangaFinish")
        finish.location = (x0 + 540.0, y0)
        finish.select = True

        panel = tree.nodes.new("CompositorNodeMangaPanel")
        panel.location = (x0 + 820.0, y0)
        panel.select = True

        tree.links.new(levels.outputs["Image"], lineart.inputs["Image"])
        tree.links.new(levels.outputs["Image"], finish.inputs["Image"])
        tree.links.new(lineart.outputs["Lines"], finish.inputs["Ink Lines"])
        tree.links.new(finish.outputs["Image"], panel.inputs["Image"])

        tree.nodes.active = panel
        return {'FINISHED'}


classes = (NODE_OT_add_manga_pipeline,)
