"""Local display names, keyed by the same stable track IDs as playlists."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import category, normalize


class TrackTitles:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.names = self._read()
        except ValueError:
            # Playback remains available. A save must read the original file
            # successfully before it may replace anything.
            self.names = {}

    def _read(self):
        try:
            names = json.loads(self.path.read_text('utf-8'))
            if not isinstance(names, dict) or not all(
                    isinstance(name, str) and name.strip() for name in names.values()):
                raise ValueError
            return names
        except FileNotFoundError:
            return {}
        except (ValueError, OSError) as exc:
            raise ValueError('无法读取 track-titles.json，已保留原有曲名记录。') from exc

    def display(self, source):
        """Keep the analysis input separate, including its clean original title."""
        original = source['title']
        title = self.names.get(source['id'], original)
        search = source['search']
        if title != original:
            search = normalize('NFKC', title).casefold() + ' ' + search
        return dict(source, title=title, original_title=original, search=search)

    def save(self, uid, title, original):
        title = title.strip()
        if not title or any(category(ch) in ('Cc', 'Cs', 'Zl', 'Zp') for ch in title):
            raise ValueError('请输入有效的单行曲名。')
        # Re-read so that renamed tracks currently offline are retained too.
        names = self._read()
        if title == original:
            names.pop(uid, None)
        else:
            names[uid] = title
        pending = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile('w', dir=self.path.parent, prefix='track-titles-',
                                    suffix='.tmp', encoding='utf-8', delete=False) as out:
                pending = Path(out.name)
                json.dump(names, out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
            pending.replace(self.path)
        except (OSError, UnicodeError) as exc:
            if pending:
                try:
                    pending.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ValueError('无法保存曲名，请检查本地数据目录的写入权限。') from exc
        self.names = names
