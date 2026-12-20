"""Offline tests. No Odoo database, network or service calls."""
import ast
import contextlib
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch, call

import transport_picking_opening as tr


class Transport(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.shell = self.stack.enter_context(patch.object(tr, 'run', side_effect=AssertionError))
        self.proc = self.stack.enter_context(patch.object(tr.subprocess, 'run', side_effect=AssertionError))

    def test_local_default(self):
        tr.main([])
        tr.main(['--source-check'])
        self.shell.assert_not_called()

    def test_database_hooks(self):
        for name in tr.NEW:
            tree = ast.parse((tr.SOURCE / name / '__init__.py').read_text())
            tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
            ns = {'AccessError': PermissionError}
            exec(compile(tree, name, 'exec'), ns)
            for t, other in ((tr.DEV, tr.STAGE), (tr.STAGE, tr.DEV)):
                env = Mock()
                env.cr.dbname = t.db
                env.cr.fetchone.return_value = (t.db, t.role)
                ns['check_database'](env)
                env.cr.execute.assert_called_once_with('SELECT current_database(), current_user')
                for pair in [(other.db, t.role), (t.db, other.role), (t.db, 'postgres')]:
                    env.cr.fetchone.return_value = pair
                    self.assertRaises(PermissionError, ns['check_database'], env)
            env = Mock()
            env.cr.dbname = 'unknown'
            self.assertRaises(PermissionError, ns['check_database'], env)
            env.cr.execute.assert_not_called()

    def test_parity_and_tamper(self):
        for name in tr.NEW:
            shutil.copytree(tr.SOURCE / name, self.root / name)
        tr.inspect_source(self.root, tr.NEW)
        self.assertRaises(RuntimeError, tr.inspect_source, self.root, {})
        path = self.root / name / 'reader.py'
        path.write_bytes(path.read_bytes() + b'\n')
        self.assertRaises(RuntimeError, tr.inspect_source, self.root, tr.NEW)

    def test_invalid_confirmation(self):
        for args in [[], ['--target', 'dev'], ['--target', 'staging', '--confirm', tr.DEV.db]]:
            self.assertRaises(RuntimeError, tr.main, ['--apply'] + args)
        self.shell.assert_not_called()

    def test_only_two_targets(self):
        self.assertEqual(set(tr.TARGETS.values()), {tr.DEV, tr.STAGE})
        for t, mode in [(tr.DEV, '-u'), (tr.STAGE, '-i')]:
            cmd = tr.upgrade_command(t)[4:]
            self.assertEqual(cmd[cmd.index(mode)+1], ','.join(tr.NEW))
            self.assertEqual(cmd[cmd.index('-d')+1], t.db)
            self.assertEqual(cmd[cmd.index('-r')+1], t.role)
            self.assertIn(f'--db-filter=^{t.db}$', cmd)
            self.assertIn('--no-http', cmd)

    def test_config_isolation(self):
        cfg = self.root / 'odoo.conf'
        t = tr.DEV._replace(config=str(cfg))
        cfg.write_text(f'[options]\ndb_user={t.role}\ndata_dir={t.data}\ndb_name={t.db}\n')
        tr.config_check(t)
        self.assertRaises(RuntimeError, tr.config_check, tr.STAGE._replace(config=str(cfg)))
        cfg.write_text(cfg.read_text() + 'db_host=unknown\n')
        self.assertRaises(RuntimeError, tr.config_check, t)

    def test_dev_source_swap(self):
        t = tr.DEV._replace(home=self.root)
        t.live.mkdir()
        for name in tr.NEW:
            (t.live / name).mkdir()
            (t.live / name / 'old').touch()
        self.shell.side_effect = None
        self.proc.side_effect = None
        create = tempfile.mkdtemp
        with patch.object(tr, 'DEV', t), patch.object(tr, 'runtime', return_value=1), \
                patch.object(tr.tempfile, 'mkdtemp', side_effect=lambda **kw: create(dir=self.root)), \
                patch.object(tr, 'verify', return_value={}), patch.object(tr, 'idle'), \
                patch.object(tr, 'baseline', return_value={}), patch.object(tr, 'backup'):
            tr.apply(t, 1)
            self.proc.assert_called_once_with(tr.upgrade_command(t), check=True)
        tr.inspect_source(t.live, tr.NEW)
        self.assertEqual(len(list(self.root.glob('*/*.old/old'))), 2)

    def test_empty_staging(self):
        with patch.object(tr, 'query') as query:
            query.return_value = '\n'.join(t+'|0' for t in tr.PLAN['tables'])
            self.assertEqual(len(tr.counts(tr.STAGE, False)), 99)
            self.assertRaises(RuntimeError, tr.counts, tr.STAGE, True)
            query.return_value = query.return_value.replace('sale_order|0', 'sale_order|1')
            self.assertRaises(RuntimeError, tr.counts, tr.STAGE, False)
            self.assertEqual(tr.counts(tr.DEV, False)['sale_order'], 1)

    def test_staging_needs_verified_dev(self):
        with patch.object(tr, 'verify', side_effect=RuntimeError) as verify:
            self.assertRaises(RuntimeError, tr.apply, tr.STAGE, 1)
            verify.assert_called_once_with(tr.DEV)
        self.shell.assert_not_called()

    def simulate(self, fail=None):
        t = tr.STAGE._replace(home=self.root)
        t.live.mkdir()
        self.shell.side_effect = None
        self.proc.side_effect = RuntimeError if fail == 'upgrade' else None
        create = tempfile.mkdtemp
        with patch.object(tr, 'STAGE', t), patch.object(tr, 'runtime', return_value=1), \
                patch.object(tr.tempfile, 'mkdtemp', side_effect=lambda **kw: create(dir=self.root)), \
                patch.object(tr, 'verify', return_value={}), patch.object(tr, 'idle'), \
                patch.object(tr, 'baseline', return_value={}), \
                patch.object(tr, 'backup', side_effect=RuntimeError if fail == 'backup' else None):
            if fail:
                self.assertRaises(RuntimeError, tr.apply, t, 1)
            else:
                tr.apply(t, 1)
        tr.inspect_source(t.live, {} if fail == 'backup' else tr.NEW)
        self.assertEqual(self.shell.call_args_list, [
            call('systemctl', 'stop', t.service),
            call('systemctl', 'stop' if fail == 'upgrade' else 'start', t.service)])

    def test_simulated_staging(self):
        self.simulate()
        self.proc.assert_called_once()

    def test_invalid_backup(self):
        self.simulate('backup')
        self.proc.assert_not_called()

    def test_failed_upgrade_no_restart(self):
        self.simulate('upgrade')


if __name__ == '__main__':
    unittest.main()
