"""Native result management, background workers and shared desktop preferences."""
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6.QtCore import QItemSelectionModel, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QDialog,QMessageBox
except ImportError:
    QT_AVAILABLE = False
else:
    from graph_research.desktop.i18n import language, set_language
    from graph_research.desktop.results_center import ResultsCenter, CleanupPreview, collect_sources
    from graph_research.desktop.model_service import ModelWorkspace
    QT_AVAILABLE = True

from graph_research.assistant.result_catalog import ResultCatalog, ResultPreferences
from graph_research.assistant.result_cleanup import ResultCleanup
from tests.test_feature_workflow import ScriptedModel


@unittest.skipUnless(QT_AVAILABLE, 'Optional Qt desktop dependency unavailable')
class CatalogViewTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        preferences = ResultPreferences(root / 'prefs.json', root / 'results')
        self.center = ResultsCenter(SimpleNamespace(results_preferences=preferences))
        end = time.monotonic() + 10
        while self.center.thread is not None and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.005)
        self.assertIsNone(self.center.thread)
        self.addCleanup(self.center.deleteLater)
        self.addCleanup(self.center.close)
        self.table = self.center.table
        self.rows = [
            dict(results_root='A', id='abc', title='P5', project='图谱',
                 pinned=True, mode='api', state='ready', updated=10, bytes=1050,
                 latest_bundle={'archive': 'A/科研对话.zip', 'availability': 'ready'}),
            dict(results_root='B', id='abc', title='P6', project='图谱',
                 pinned=False, mode='offline', state='ready', updated=9, bytes=560,
                 latest_bundle={'archive': 'B/P6.zip', 'availability': 'ready'}),
            dict(results_root='B', id='def', title='快照', project='谱极值',
                 pinned=True, mode='api', state='ready', updated=8, bytes=0,
                 latest_bundle=None),
        ]
        self.center.loaded(self.rows)

    def test_reordering_and_filtering_keep_only_selected_identities(self):
        self.table.selectRow(0)
        self.table.selectionModel().select(
            self.table.model().index(2, 0),
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
        )
        self.rows[1]['updated'] = 12
        self.center.loaded(self.rows)
        self.assertCountEqual(self.center.selected(), [self.rows[0], self.rows[2]])
        self.center.search.setText('P5')
        self.assertEqual(self.center.selected(), [self.rows[0]])
        self.center.search.setText('P6')
        self.assertFalse(self.center.selected())
        self.assertFalse(self.center.cleanup_button.isEnabled())
        self.assertFalse(self.center.detail.toolTip())

    def test_sort_by_size_uses_numeric_values_and_survives_refresh(self):
        self.table.selectRow(0)
        header = self.table.horizontalHeader()
        header.setSortIndicator(4, Qt.SortOrder.AscendingOrder)
        self.assertEqual([row['bytes'] for row in self.table.model().rows], [0, 560, 1050])
        self.assertEqual(self.center.selected(), [self.rows[0]])
        self.center.loaded(self.rows)
        self.assertEqual(self.table.currentIndex().row(), 2)
        self.assertEqual(self.center.selected(), [self.rows[0]])

    def test_search_combines_terms_and_reset_clears_all_filters(self):
        self.center.search.setText('图谱 abc p5')
        self.center.mode.setCurrentIndex(self.center.mode.findData('api'))
        self.center.only_pinned.setChecked(True)
        self.assertEqual(self.center.count_label.text(), '1 / 3')
        self.center.search.setText('P6')
        self.assertEqual(self.table.rowCount(), 0)
        self.assertIn('没有匹配', self.center.detail.text())
        self.center.reset_button.click()
        self.assertEqual(self.center.count_label.text(), '3 / 3')
        self.assertFalse(self.center.reset_button.isEnabled())
        self.table.selectRow(2)
        self.assertFalse(self.center.open_button.isEnabled())
        self.assertTrue(self.center.versions_button.isEnabled())

    def test_keyboard_search_selects_a_match_without_opening_location(self):
        self.center.show()
        self.app.processEvents()
        self.center.search.setText('P6')
        self.center.search.setFocus()
        with patch('graph_research.desktop.results_center.QFileDialog.getExistingDirectory',
                   return_value='') as location:
            QTest.keyClick(self.center.search, Qt.Key.Key_Return)
            location.assert_not_called()
        self.assertEqual(self.center.selected(), [self.rows[1]])
        QTest.keyClick(self.table, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.center.search.selectedText(), 'P6')

    def test_language_switch_preserves_titles_paths_and_selected_identity(self):
        self.addCleanup(set_language, language())
        self.table.selectRow(0)
        set_language('en')
        model = self.table.model()
        self.assertEqual(model.index(2, 0).data(), '快照')
        self.assertEqual(model.index(0, 5).data(), 'Saved')
        self.assertEqual(model.index(0, 6).data(), 'Yes')
        self.assertEqual(self.center.detail.text(), 'A/科研对话.zip')
        self.assertEqual(self.center.selected(), [self.rows[0]])


@unittest.skipUnless(QT_AVAILABLE,'Optional Qt desktop dependency unavailable')
class ResultsCenterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.workspace=ModelWorkspace(self.root/'workspace')
        # Analysis-only session avoids a native worker for UI bookkeeping tests.
        self.workspace.session.ask('路径图研究',ScriptedModel([{'action':'final','answer':'结构分析'}]))
        self.center=ResultsCenter(self.workspace);self.wait();self.addCleanup(self.cleanup)

    def cleanup(self):
        self.wait();self.center.close();self.center.deleteLater();self.app.processEvents();self.temp.cleanup()

    def wait(self):
        end=time.monotonic()+15
        while self.center.thread is not None and time.monotonic()<end:self.app.processEvents();time.sleep(.005)
        self.app.processEvents();self.assertIsNone(self.center.thread,'Result manager worker did not finish')

    def test_filters_selection_pin_and_verified_open(self):
        self.assertEqual(self.center.table.rowCount(),1);self.center.table.selectRow(0)
        self.assertTrue(self.center.open_button.isEnabled());self.assertIn('.zip',self.center.detail.text())
        self.center.toggle_pin();self.wait();self.center.only_pinned.setChecked(True)
        self.assertEqual(self.center.table.rowCount(),1);self.assertEqual(self.center.pin_button.text(),'取消保留')
        self.center.search.setText('不存在的课题');self.assertEqual(self.center.table.rowCount(),0)
        self.center.search.clear();self.center.table.selectRow(0)
        with patch('graph_research.desktop.results_center.QDesktopServices.openUrl',return_value=True) as opened:
            self.center.open_result();self.wait();self.assertEqual(opened.call_count,1)
            self.assertTrue(Path(opened.call_args.args[0].toLocalFile()).is_file())

    def test_snapshot_uses_selected_session_and_new_location_only_applies_to_new_sessions(self):
        original=self.workspace.session;self.workspace.new_session()
        self.center.table.selectRow(0);self.center.snapshot();self.wait()
        catalog=ResultCatalog(original.results_directory)
        self.assertEqual(len(catalog.list_versions(original.session_id)),2)
        selected=self.root/'new-results'
        with patch('graph_research.desktop.results_center.QFileDialog.getExistingDirectory',return_value=str(selected)):
            self.center.choose_directory();self.wait()
        model=ModelWorkspace(self.root/'model',results_preferences=self.workspace.results_preferences)
        self.assertEqual(model.session.results_directory,selected)
        self.workspace.open_session(original.directory);self.assertEqual(self.workspace.session.results_directory,original.results_directory)
        self.workspace.new_session();self.assertEqual(self.workspace.session.results_directory,selected)
        self.assertEqual(len(collect_sources(self.workspace.results_preferences)),1)

    def test_cleanup_preview_cancel_keeps_files_then_recycle_and_restore(self):
        session=self.workspace.session;catalog=ResultCatalog(session.results_directory);cleaner=ResultCleanup(catalog)
        preview=cleaner.preview([session.session_id],'task');result=[{'root':str(catalog.root),'preview':preview}]
        dialog=CleanupPreview(result,'task',self.center)
        self.assertIn('清理',dialog.windowTitle());dialog.close();dialog.deleteLater()
        with patch.object(CleanupPreview,'exec',return_value=QDialog.DialogCode.Rejected):self.center.review_cleanup(result,'task')
        self.assertTrue(Path(session.result_bundle['archive']).is_file())
        preview=cleaner.preview([session.session_id],'task');result=[{'root':str(catalog.root),'preview':preview}]
        with patch.object(CleanupPreview,'exec',return_value=QDialog.DialogCode.Accepted),patch.object(QMessageBox,'information'):
            self.center.review_cleanup(result,'task');self.wait()
        self.assertEqual(self.center.table.rowCount(),0)
        operation=cleaner.list_operations()[0];cleaner.restore(operation['id']);self.center.refresh();self.wait()
        self.assertEqual(self.center.table.rowCount(),1)

    def test_background_failure_leaves_dialog_usable_and_close_waits_for_worker(self):
        def fail():raise ValueError('测试失败说明')
        self.center.start(fail);self.center.reject();self.assertIsNotNone(self.center.thread);self.wait()
        self.assertIn('测试失败说明',self.center.feedback.text());self.assertTrue(self.center.close_button.isEnabled())

    def test_import_remembers_an_existing_managed_root_without_copying_it_again(self):
        from graph_research.assistant import ResearchSession
        other=ResearchSession(self.root/'other-session',results_directory=self.root/'other-results')
        other.ask('外部成果',ScriptedModel([{'action':'final','answer':'分析'}]));archive=Path(other.result_bundle['archive'])
        with patch('graph_research.desktop.results_center.QFileDialog.getExistingDirectory',return_value=str(other.directory)),patch.object(QMessageBox,'information'):
            self.center.import_legacy();self.wait()
        self.assertEqual(self.center.table.rowCount(),2);self.assertTrue(archive.is_file());self.assertEqual(len(list((self.root/'other-results').rglob('*.zip'))),1)


if __name__=='__main__':unittest.main()
