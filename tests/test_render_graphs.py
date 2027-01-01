"""Publishing checks use dummy figures, without graphics dependencies or models."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.render_graphs import publish_figures, retry_file_operation


class FigurePublishingTests(unittest.TestCase):
    def test_publishes_all_formats_without_touching_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging, destination = root/'stage', root/'results'
            source = staging/'comparison-v1/success.svg'
            source.parent.mkdir(parents=True)
            destination.mkdir()
            data = destination/'tables.json'
            data.write_bytes(b'original analysis')
            for suffix in ('.svg', '.pdf', '.png'):
                source.with_suffix(suffix).write_bytes(suffix.encode())
            result = publish_figures({'svg_files': [str(source)],
                                      'pdf_files': [str(source.with_suffix('.pdf'))]},
                                     staging, destination, True)
            self.assertEqual(result, [destination/'comparison-v1/success.svg'])
            for suffix in ('.svg', '.pdf', '.png'):
                self.assertEqual(result[0].with_suffix(suffix).read_bytes(), suffix.encode())
            self.assertEqual(data.read_bytes(), b'original analysis')
            self.assertFalse(list(destination.rglob('*.tmp')))

    def test_locked_destination_is_reported_before_any_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging, destination = root/'stage', root/'results'
            source = staging/'comparison-v1/success.svg'
            source.parent.mkdir(parents=True)
            target = destination/'comparison-v1/success.svg'
            target.parent.mkdir(parents=True)
            target.write_bytes(b'original figure')
            source.write_bytes(b'new figure')
            original_open = Path.open

            def locked_open(path, mode='r', *args, **kwargs):
                if path == target and mode == 'r+b':
                    raise PermissionError('file locked')
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, 'open', locked_open), patch('tools.render_graphs.os.replace') as replace:
                with self.assertRaisesRegex(RuntimeError, r'Cannot write figure:.*success.svg.*graph-preview'):
                    publish_figures({'svg_files': [str(source)], 'pdf_files': []},
                                    staging, destination, False)
                replace.assert_not_called()
            self.assertEqual(target.read_bytes(), b'original figure')

    def test_transient_windows_lock_is_retried(self):
        error = PermissionError('sharing violation')
        error.winerror = 32
        with patch('tools.render_graphs.time.sleep') as sleep:
            from unittest.mock import Mock
            operation = Mock(side_effect=[error, 'saved'])
            self.assertEqual(retry_file_operation(operation), 'saved')
            self.assertEqual(operation.call_count, 2)
            sleep.assert_called_once_with(.1)

    def test_other_permissions_are_not_retried(self):
        with patch('tools.render_graphs.time.sleep') as sleep:
            from unittest.mock import Mock
            operation = Mock(side_effect=PermissionError('access denied'))
            with self.assertRaises(PermissionError):
                retry_file_operation(operation)
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
