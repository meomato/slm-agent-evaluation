"""Reject wrong IDs/paths and distinguish bad citations from unknown notation."""
import io
import json
import unittest
import zipfile
from tools.peer_review_intake import Evidence,json_path,no_duplicates,safe_member,select_masters


class PeerIntakeTests(unittest.TestCase):
    def test_incoming_paths_and_duplicate_keys_are_fail_closed(self):
        for name in ('../outside.json','/outside.json','C:/outside.json','a/../../outside.json'):
            with self.assertRaises(ValueError):safe_member(name)
        with self.assertRaises(ValueError):no_duplicates([('verdict',True),('verdict',False)])

    def test_json_pointer_and_reviewer_dot_notation(self):
        data={'steps':[{'process':{'key/a~b':True}}]}
        self.assertIs(json_path(data,'#/steps/0/process/key~1a~0b'),True)
        self.assertIs(json_path(data,'steps[0].process')['key/a~b'],True)
        self.assertEqual(json_path({'messages':[0,1,2,3,4]},'messages[0..2,4]'),[0,1,2,4])
        self.assertEqual(json_path({'calls':'[{"a":1},{"a":2}]'},'calls[0..1].a'),[1,2])
        self.assertIs(json_path(data,'#'),data)
        with self.assertRaises(IndexError):json_path(data,'steps[1]')

    def test_locators_validate_actual_targets_without_grading(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('cases/C1/session-1.jsonl',json.dumps({'messages':[{'role':'user'}]}))
            archive.writestr('cases/C1/audit.json',json.dumps([{'sequence':3}]))
            archive.writestr('cases/C1/answer-1.txt','one\ntwo\n')
            archive.writestr('POLICY.txt','policy\n')
            archive.writestr('cases/C1/reference/tool.py','line1\nline2\n')
        with zipfile.ZipFile(stream) as archive:
            evidence=Evidence(archive)
            for reference in ('session-1.jsonl:messages[0]','session-1.jsonl:1','audit.json:sequence=3','answer-1.txt:1-2','POLICY.txt:1','reference/tool.py:2'):
                self.assertEqual(evidence.locate('C1',reference)['status'],'valid')
            for reference in ('session-1.jsonl:messages[1]','audit.json:sequence=2','answer-1.txt:3','cases/C2/audit.json'):
                self.assertEqual(evidence.locate('C1',reference)['status'],'invalid')
            self.assertEqual(evidence.locate('C1','audit.json:sequence=1,2')['status'],'unparsed')

    def test_master_parts_cannot_silently_duplicate_or_drop_cases(self):
        ids=[f'C{i}' for i in range(480)]
        docs={f'reviewer-1-part0{i+1}.json':{'cases':[{'case_id':c} for c in ids[i*240:(i+1)*240]]} for i in range(2)}
        rows,_,_=select_masters(docs,1,ids)
        self.assertEqual(len(rows),480)
        docs['reviewer-1-part02.json']['cases'][0]['case_id']=ids[0]
        with self.assertRaises(ValueError):select_masters(docs,1,ids)


if __name__=='__main__':unittest.main()
