# SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
#
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import os
import socket
import struct
import sys
import tempfile
import time
import unittest

import _alloy
import bpy
from bpy_extras import alloy_finishing


class AlloyBridgeTest(unittest.TestCase):
    def test_snapshot_expires_on_edit_and_removal(self):
        material = bpy.data.materials.new("Alloy bridge test")
        cube = next(obj for obj in bpy.context.scene.objects if obj.type == 'MESH')
        cube.data.materials.append(material)
        bpy.context.view_layer.update()
        snapshot = _alloy.snapshot(material)
        _alloy.validate_snapshot(snapshot, True)
        material.diffuse_color = (0.3, 0.5, 0.7, 1.0)
        bpy.context.view_layer.update()
        with self.assertRaises(ReferenceError):
            _alloy.validate_snapshot(snapshot)
        snapshot = _alloy.snapshot(material)
        bpy.data.materials.remove(material)
        with self.assertRaises(ReferenceError):
            _alloy.validate_snapshot(snapshot)

    def test_z_scene_reset_invalidates_handles(self):
        snapshot = _alloy.snapshot(bpy.context.scene)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with self.assertRaises(ReferenceError):
            _alloy.validate_snapshot(snapshot)

    def test_fractional_stem_placement_crosses_native_abi(self):
        self.assertEqual(_alloy.place_stem(64016, 48000, 101, 48000, 30000, 1001), (111, 0.0))
        with self.assertRaises(OverflowError):
            _alloy.place_stem(-1, 48000, 101, 48000, 30000, 1001)

    @unittest.skipUnless(sys.platform == "linux", "Local Alloy Sync requires Linux")
    def test_peer_can_move_a_blender_timeline_through_the_native_bridge(self):
        with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as server:
            path = os.path.join(directory, "sync.sock")
            server.bind(path)
            os.chmod(path, 0o600)
            server.listen()
            server.settimeout(3)
            client = _alloy.sync_open("Demo", "alloy.integration", 24, 1, 48000, 256, (0, 0, 0, 0),
                                      False, False, path)
            scene = bpy.context.scene
            bridge = alloy_finishing.Bridge(client=client)
            alloy_finishing._bridges[scene.session_uid] = bridge
            self.addCleanup(alloy_finishing.clear_bridges)

            def wait_for(condition):
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    alloy_finishing._poll_bridges()
                    if condition():
                        return
                    time.sleep(0.01)
                self.fail(bridge.status)

            with server.accept()[0] as peer, peer.makefile("rb") as wire:
                peer.settimeout(3)
                length = struct.unpack("!I", wire.read(4))[0]
                self.assertEqual(json.loads(wire.read(length))["project_id"], "Demo")

                def send(sequence, message_type, payload):
                    message = json.dumps({
                        "version": 1, "seq": sequence, "revision": 1,
                        "project_id": "Demo", "session_id": "dori.fixture",
                        "message": {"type": message_type, "payload": payload},
                    }).encode()
                    peer.sendall(struct.pack("!I", len(message)) + message)

                send(1, "handshake", {
                    "protocol_version": 1, "session_id": "dori.fixture",
                    "capabilities": ["transport.writer", "snapshot.recovery"],
                    "sample_rate": 48000, "buffer_size": 256, "smpte_origin": [0, 0, 0, 0],
                    "fps": {"numerator": 24, "denominator": 1, "drop_frame": False},
                })
                wait_for(lambda: alloy_finishing.bridge_status(scene) == "Dori: Connected (reader)")
                with self.assertRaises(PermissionError):
                    _alloy.sync_send(client, b'{"type":"marker_sync","payload":{"markers":[]}}')
                send(2, "playhead", {"frame": 18, "subframe": 0.5})
                wait_for(lambda: bridge.pending is not None)
                self.assertEqual(bpy.ops.scene.alloy_dori_bridge(action='APPLY'), {'FINISHED'})
                self.assertEqual((scene.frame_current, scene.frame_subframe), (18, 0.5))
                self.assertEqual(bpy.ops.scene.alloy_dori_bridge(action='DISCONNECT'), {'FINISHED'})
                self.assertEqual(alloy_finishing.bridge_status(scene), "Dori: Disconnected")


if __name__ == "__main__":
    unittest.main(argv=[__file__])
