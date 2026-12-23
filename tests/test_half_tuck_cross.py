import tempfile
import unittest
from pathlib import Path

import app


class HalfTuckCrossTests(unittest.TestCase):
    def test_foot_page_offers_lower_leg_and_feet_crosses(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', camera_azimuth='Front view',
                                   primary_framing='Full-body framing', pose_archetype='sitting_half_tuck',
                                   sitting_base_text='Sitting in a half-tuck pose')
            record['pose_node_id'] = 'sitting_half_tuck_shin_visibility'
            workspace.apply_option('pose', 'sitting_half_tuck_shin_visibility', 'half_tuck_shins_visible', ['a.png'])
            record = workspace.data['a.png']
            record['pose_node_id'] = 'sitting_foot_stance'
            node = workspace.get_node_options('pose', 'sitting_foot_stance', 'a.png', ['a.png'])
            labels = [o['display_label'] for o in node.get('ui_buckets') or node['buckets']]
            for label in ('Crossed at shins', 'Feet crossed', 'Crossed at ankles'):
                self.assertIn(label, labels)
            workspace.apply_option('pose', 'sitting_foot_stance', 'sit_feet_crossed_feet', ['a.png'])
            record = workspace.data['a.png']
            self.assertNotIn(record['pose_node_id'], ('sitting_lower_cross_tier', 'sitting_foot_side'))
            legs = app.trees.compile_all_fields(record['state'])['LEG CONFIGURATION']
            self.assertIn('feet crossed', legs)
