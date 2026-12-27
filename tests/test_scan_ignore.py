import unittest

from tests.test_library import LibraryFixture, packed


class ScanIgnoreTests(LibraryFixture,unittest.TestCase):
    def names(self):
        return {b['name'] for b in self.lib.listing({'limit':100})['items']}

    def write(self,rel,text='正文'):
        path = self.root/rel;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(text,encoding='utf-8');return path

    def pages(self,folder,count=30,words=20):
        for n in range(1,count+1):self.write(f'{folder}/{n:03}.txt',f'{n}'+'字'*words)

    def test_software_folders_and_markers_are_skipped_on_disk_and_in_archives(self):
        before = self.names()
        self.write('项目/venv/pyvenv.cfg');self.write('项目/venv/说明.txt')
        self.write('项目/lib/site-packages/numpy/LICENSE.txt');self.write('项目/numpy-2.5.dist-info/entry_points.txt')
        self.write('项目/node_modules/a/README.md');self.write('草稿/.shuyuignore','');self.write('草稿/更深/一页.txt')
        self.write('项目/成品.txt')
        (self.root/'软件.zip').write_bytes(packed({'x/site-packages/a/LICENSE.txt':b'license','x/包内书.txt':'书'.encode()}))
        self.scan()
        self.assertEqual(self.names()-before,{'成品.txt','包内书.txt'})
        self.scan()
        self.assertEqual(self.names()-before,{'成品.txt','包内书.txt'},'cached archives stay filtered')

    def test_marker_at_the_top_does_not_empty_the_library(self):
        before = self.names();self.write('.shuyuignore','');self.scan()
        self.assertEqual(self.names(),before)

    def test_ignore_survives_scans_and_restore_brings_books_back_with_their_data(self):
        self.write('项目/work/稿.txt');self.write('项目/work/深/稿二.txt');self.write('项目/work2/成品.txt');self.scan()
        uid = self.book('稿')['id']
        self.lib.classifier.save({'id':uid,'level':'清水','relationship':'BL','pairing':'','tags':[]})
        self.lib.ignored.change({'action':'ignore','path':'项目/work'})
        self.assertFalse({'稿.txt','稿二.txt'}&self.names());self.assertIn('成品.txt',self.names())
        self.scan()
        self.assertFalse({'稿.txt','稿二.txt'}&self.names())
        self.assertTrue((self.root/'项目/work/稿.txt').is_file())
        self.lib.ignored.change({'action':'restore','path':'项目/work'})
        with self.lib.scan_lock:pass
        self.assertTrue({'稿.txt','稿二.txt'}<=self.names())
        self.assertEqual(self.book('稿')['classification']['level'],'清水')

    def test_numbered_short_texts_are_suggested_not_hidden(self):
        self.pages('项目/draft');self.pages('少',29);self.pages('长篇',30,3000);self.scan()
        self.assertEqual([(s['path'],s['count']) for s in self.lib.ignored.suggestions()],[('项目/draft',30)])
        self.assertEqual(self.lib.stats()['folder_suggestions'],1)
        self.assertEqual(self.lib.listing({'q':'001'})['total'],3)
        self.lib.ignored.change({'action':'keep','path':'项目/draft'});self.scan()
        self.assertEqual(self.lib.ignored.suggestions(),[])
        self.assertEqual(self.lib.listing({'q':'001'})['total'],3)

    def test_undecided_and_ignored_folders_do_not_reach_automatic_cleanup(self):
        auto = self.lib.auto;auto.start = lambda:None
        auto.enqueue();self.pages('项目/draft');self.write('新书.txt');self.scan()
        self.assertEqual(auto.enqueue(),1)
        self.lib.ignored.change({'action':'keep','path':'项目/draft'})
        self.assertEqual(auto.enqueue(),30)
        self.lib.ignored.change({'action':'ignore','path':'项目/draft'})
        self.assertEqual(auto.status()['counts'],{'queued':1})
        self.assertEqual(auto._next(),self.book('新书')['id'])

    def test_paths_outside_the_library_are_refused(self):
        for path in ['','/','..','未整理/../..','C:/x','a\\b','没有这个文件夹',None]:
            with self.assertRaises(ValueError,msg=path):self.lib.ignored.change({'action':'ignore','path':path})


if __name__=='__main__':unittest.main()
