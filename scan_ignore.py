"""Folders the scan leaves out: the reader's own list, `.shuyuignore` markers and software folders. Files stay on disk."""
import json
from pathlib import Path, PurePosixPath
import re
from statistics import median
import threading

MARKER = '.shuyuignore'
SOFTWARE = re.compile(r'(site-packages|dist-packages|node_modules|__pycache__|.+\.(dist|egg)-info)',re.I)
# A folder of many short, numbered texts (001.txt, p001.txt, p386.layout.txt) is usually page-by-page working files.
# Novels split by chapter look alike but run longer, so these are only suggested, never hidden without a click.
PAGE_NAME = re.compile(r'[a-z_-]{0,6}\d{1,5}(\.[a-z]+)?',re.I)
PAGE_COUNT,PAGE_SHARE,PAGE_WORDS = 30,.8,2500


def software_folder(name):
    return bool(SOFTWARE.fullmatch(name))


def marked_folder(files):
    """pyvenv.cfg is what Python itself puts at the top of every virtual environment."""
    return MARKER in files or 'pyvenv.cfg' in files


def software_member(chain):
    """Whether a file inside an archive sits in a software folder."""
    return any(software_folder(part) for member in chain for part in member.replace('\\','/').split('/')[:-1])


def inside(rel,folder):
    rel,folder = rel.casefold(),folder.casefold()
    return rel==folder or rel.startswith(folder+'/')


class IgnoredFolders:
    def __init__(self,lib):
        self.lib = lib
        self.lock = threading.Lock()
        self.cache = None

    def invalidate(self):
        self.cache = None

    def _load(self):
        """{'ignored':[...],'kept':[...]} for the current library; each library location has its own lists."""
        with self.lib.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key='ignored_folders'").fetchone()
        everything = json.loads(row[0]) if row else {}
        return everything,everything.get(self.lib.root,{'ignored':[],'kept':[]})

    def folders(self):
        return self._load()[1]['ignored']

    def suggestions(self):
        root = self.lib.root;cache = self.cache
        if cache and cache[0]==root:return cache[1]
        kept = {path.casefold() for path in self._load()[1]['kept']}
        with self.lib.db() as db:
            rows = db.execute("""SELECT b.rel,b.size,m.word_count FROM books b
              LEFT JOIN book_text_metrics m ON m.book_id=b.id AND m.version_id=''
              WHERE b.root=? AND b.missing=0 AND b.container='' AND b.ext IN ('.txt','.text','.md') AND b.rel LIKE '%/%'""",(root,)).fetchall()
        groups = {}
        for row in rows:
            folder,name = row['rel'].rsplit('/',1)
            # Before a book is counted, three bytes per character is close enough.
            groups.setdefault(folder,[]).append((name,row['word_count'] if row['word_count'] is not None else row['size']/3))
        found = []
        for folder,files in groups.items():
            pages = [f for f in files if PAGE_NAME.fullmatch(PurePosixPath(f[0]).stem)]
            if len(pages)>=PAGE_COUNT and len(pages)>=PAGE_SHARE*len(files) and median(f[1] for f in pages)<=PAGE_WORDS and folder.casefold() not in kept:
                found.append({'path':folder,'count':len(files),'words':round(median(f[1] for f in pages)),'samples':sorted(f[0] for f in pages)[:3]})
        found.sort(key=lambda item:item['path'])
        self.cache = (root,found)
        return found

    def public(self):
        return {'root':self.lib.root,'ignored':self.folders(),'suggestions':self.suggestions(),'marker':MARKER}

    def change(self,data):
        """ignore hides a folder, restore brings it back, keep stops suggesting it."""
        action = data.get('action');path = data.get('path')
        if action not in {'ignore','restore','keep'}:raise ValueError('无效的操作。')
        if not isinstance(path,str) or not path.strip('/') or '\\' in path or ':' in path or any(p in {'','.','..'} for p in path.split('/')):
            raise ValueError('无效的文件夹路径。')
        root = self.lib.root
        if action!='restore' and not (Path(root)/path).is_dir():raise ValueError('书库里没有这个文件夹。')
        with self.lock:
            everything,lists = self._load()
            ignored = [p for p in lists['ignored'] if p.casefold()!=path.casefold()]
            kept = [p for p in lists['kept'] if p.casefold()!=path.casefold()]
            if action=='ignore':ignored = sorted([p for p in ignored if not inside(p,path)]+[path])
            else:kept = sorted(kept+[path])
            everything[root] = {'ignored':ignored,'kept':kept}
            with self.lib.db() as db:
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('ignored_folders',json.dumps(everything,ensure_ascii=False)))
                if action=='ignore':
                    # Same mark as a file that left the library: categories, versions and counts return with a restore.
                    match = (root,path,len(path)+1,path+'/')
                    db.execute('UPDATE books SET missing=1 WHERE root=? AND (rel=? OR substr(rel,1,?)=?)',match)
                    db.execute('UPDATE archive_catalog SET present=0 WHERE root=? AND (rel=? OR substr(rel,1,?)=?)',match)
            self.invalidate()
        if action=='ignore':self.lib.organizer.refresh();self.lib.wishlist.refresh()
        if action!='keep':
            # A scan already under way may have passed the folder with the old list.
            if self.lib.scan_state['running']:threading.Thread(target=self.lib._scan_after_current,daemon=True).start()
            elif action=='restore':self.lib.start_scan()
        return self.public()
