import unittest
from unittest.mock import patch

from sync_default_branch import align


class DefaultBranchTests(unittest.TestCase):
    def test_public_source_can_keep_private_target(self):
        metadata = {'id': 1, 'name': 'fixture', 'private': True,
                    'owner': {'login': 'ckstock'}, 'default_branch': 'main'}
        outputs = [b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n', b'ref: refs/heads/main\tHEAD\n']
        with patch('sync_default_branch.Mirror.git', side_effect=outputs), patch('sync_default_branch.api', return_value=metadata) as api:
            align('fixture', 'ckstock', 'fixture', False)
            self.assertTrue(all(len(call.args) == 1 for call in api.call_args_list))

    def test_already_aligned_does_not_patch(self):
        metadata = {'id': 1, 'name': 'fixture', 'private': False,
                    'owner': {'login': 'ckstock'}, 'default_branch': 'main'}
        outputs = [b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n', b'ref: refs/heads/main\tHEAD\n']
        with patch('sync_default_branch.Mirror.git', side_effect=outputs), patch('sync_default_branch.api', return_value=metadata) as api:
            align('fixture', 'ckstock', 'fixture', False)
            self.assertTrue(all(len(call.args) == 1 for call in api.call_args_list))

    def test_wrong_owner_stops_before_patch(self):
        metadata = {'id': 1, 'name': 'fixture', 'private': False, 'owner': {'login': 'someone-else'}}
        with patch('sync_default_branch.Mirror.git', side_effect=[b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n']), patch('sync_default_branch.api', return_value=metadata) as api:
            with self.assertRaises(RuntimeError):
                align('fixture', 'ckstock', 'fixture', False)
            self.assertEqual(api.call_count, 1)

    def test_wrong_git_head_readback_fails(self):
        metadata = {'id': 1, 'name': 'fixture', 'private': False,
                    'owner': {'login': 'ckstock'}, 'default_branch': 'main'}
        with patch('sync_default_branch.Mirror.git', side_effect=[b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n', b'ref: refs/heads/old\tHEAD\n']), patch('sync_default_branch.api', return_value=metadata):
            with self.assertRaises(RuntimeError):
                align('fixture', 'ckstock', 'fixture', False)

    def test_changes_only_landing_branch_and_preserves_display_name(self):
        before = {'id': 1, 'name': 'Existing display name', 'private': False,
                  'owner': {'login': 'ckstock'}, 'default_branch': 'old'}
        after = dict(before, default_branch='main')
        outputs = [b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n',
                   b'ref: refs/heads/main\tHEAD\nabc\tHEAD\n']
        with patch('sync_default_branch.Mirror.git', side_effect=outputs), patch('sync_default_branch.api', side_effect=[before, {}, after]) as api:
            align('fixture', 'ckstock', 'sap_rpa', False)
            self.assertEqual(api.call_args_list[1].args[1], {'name': 'Existing display name', 'default_branch': 'main'})

    def test_wrong_visibility_stops_before_patch(self):
        before = {'id': 1, 'name': 'fixture', 'private': False, 'owner': {'login': 'ckstock'}}
        with patch('sync_default_branch.Mirror.git', side_effect=[b'refs/remotes/origin/main\n', b'abc\trefs/heads/main\n']), patch('sync_default_branch.api', return_value=before) as api:
            with self.assertRaises(RuntimeError):
                align('fixture', 'ckstock', 'fixture', True)
            self.assertEqual(api.call_count, 1)

    def test_missing_target_branch_stops_before_api(self):
        with patch('sync_default_branch.Mirror.git', side_effect=[b'refs/remotes/origin/main\n', b'']), patch('sync_default_branch.api') as api:
            with self.assertRaises(RuntimeError):
                align('fixture', 'ckstock', 'fixture', False)
            api.assert_not_called()


if __name__ == '__main__':
    unittest.main()
