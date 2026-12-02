import asyncio
import hashlib
import io
import json
import tempfile
from pathlib import Path
from openpyxl import Workbook
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from backend import course_data, course_advice, course_agent, store
from backend.learning_chat import ChatRequest


def invoke(coro):
    try:
        coro.send(None)
    except StopIteration as result:
        return result.value
    finally:
        coro.close()
    raise AssertionError('unexpected asynchronous suspension')


def upload(data):
    class MemoryUpload:
        filename = 'scores.csv'

        async def read(self, size):
            return data[:size]
    return MemoryUpload()


class CourseDataTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(store, 'ROOT', Path(self.enterContext(tempfile.TemporaryDirectory()))))
        self.course = course_data.create_course(course_data.Course(name='语文'))

    def test_preview_decimal_and_import_trash_restore(self):
        raw = '学号,姓名,成绩,满分,评价\n01,小明,3.5,5,进步\n02,小红,0,5,\n'.encode()
        parsed = course_data.parse('scores.csv', raw)
        self.assertEqual(parsed['issues'], [])
        self.assertEqual(parsed['rows'][0]['score'], '3.5')
        result = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(parsed['mapping']), hashlib.sha256(raw).hexdigest(), upload(raw)))
        self.assertEqual(result['count'], 2)
        self.assertEqual(len(course_data.records(self.course['id'])), 2)
        course_data.change_batch(result['batch_id'], 'trash')
        self.assertEqual(course_data.records(self.course['id']), [])
        course_data.change_batch(result['batch_id'], 'restore')
        self.assertEqual(len(course_data.records(self.course['id'])), 2)
        other = course_data.create_course(course_data.Course(name='历史'))
        self.assertEqual(course_data.records(other['id']), [])

    def test_invalid_rows_and_identity_conflict_are_atomic(self):
        raw = '学号,姓名,成绩,满分\n1,甲,6,5\n'.encode()
        self.assertEqual(len(course_data.parse('scores.csv', raw)['issues']), 1)
        initial = '学号,姓名,成绩\n1,甲,2\n'.encode()
        mapping = course_data.parse('scores.csv', initial)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(initial).hexdigest(), upload(initial)))
        conflict = '学号,姓名,成绩\n2,丙,3\n1,乙,2\n'.encode()
        with self.assertRaises(HTTPException):
            invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(conflict).hexdigest(), upload(conflict)))
        self.assertEqual(len(course_data.records(self.course['id'])), 1)
        self.assertEqual(len(course_data.batches(self.course['id'])), 1)

    def test_comment_and_missing_data(self):
        data = course_data.parse('scores.csv', '姓名,评价\n小明,表达清楚\n'.encode())
        self.assertEqual(data['rows'][0]['comment'], '表达清楚')
        self.assertIsNone(data['rows'][0]['score'])
        self.assertTrue(course_data.parse('scores.csv', '姓名,其他\n小明,x\n'.encode())['missing'])

    def test_legacy_comment_migration_is_idempotent(self):
        raw = '学号,评价\n1,表达清楚\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        with store.db() as conn:
            conn.execute("UPDATE cd_record SET kind='total'")
        course_data.migrate_comments()
        course_data.migrate_comments()
        self.assertEqual(course_data.records(self.course['id'])[0]['kind'], 'comment')

    def test_same_name_without_identifier_never_silently_merges(self):
        raw = '姓名,评价\n小明,积极\n小明,认真\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        with self.assertRaises(HTTPException):
            invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        self.assertEqual(course_data.records(self.course['id']), [])

    def test_multisheet_wide_import_and_identity_choices(self):
        book = Workbook()
        book.active.title = '成绩'
        book.active.append(['学号', '姓名', '总分', '第1题', '第2题'])
        book.active.append(['01', '小明', 3.5, 1.5, 2])
        sheet = book.create_sheet('评价')
        sheet.append(['学号', '姓名', '评价'])
        sheet.append(['01', '小明', '表达清楚'])
        stream = io.BytesIO()
        book.save(stream)
        raw = stream.getvalue()
        config = {'sheets': [
            {'sheet': '成绩', 'mapping': {'student_id':'学号','student_name':'姓名','score':'总分'}, 'wide_columns':['第1题','第2题']},
            {'sheet': '评价', 'mapping': {'student_id':'学号','student_name':'姓名','comment':'评价'}, 'wide_columns':[]},
        ]}
        parsed = course_data.parse_selection('scores.xlsx', raw, config)
        self.assertEqual(len(parsed['rows']), 4)
        self.assertEqual([row.get('question', '') for row in parsed['rows']], ['', '第1题', '第2题', ''])
        source = upload(raw)
        source.filename = 'scores.xlsx'
        result = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(config), hashlib.sha256(raw).hexdigest(), source))
        self.assertEqual(result['count'], 4)
        records = course_data.records(self.course['id'])
        self.assertEqual(len({row['student_id'] for row in records}), 1)
        with store.db() as conn:
            candidates = course_data.identity_candidates(conn, '一班', parsed['rows'])
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]['candidates'][0]['external_id'], '01')

    def test_wide_maximum_and_activity_validation(self):
        raw = '学号,第1题\n01,1.5\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':{'student_id':'学号'}, 'wide_columns':['第1题'],
                              'wide_maximums':{'第1题':'2'}, 'activity':'期中'}]}
        result = course_data.parse_selection('scores.csv', raw, config)
        self.assertEqual(result['rows'][0]['maximum'], '2')
        self.assertEqual(result['rows'][0]['activity'], '期中')
        config['sheets'][0]['wide_maximums']['第1题'] = '1'
        self.assertIn('超过满分', result := course_data.parse_selection('scores.csv', raw, config)['issues'][0]['reason'])

    def test_course_profile_and_chat_exclude_trashed_records(self):
        raw = '学号,姓名,成绩,评价\n01,小明,3.5,表达清楚\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        result = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        profile = course_data.course_profile(self.course['id'])
        student = profile['students'][0]['id']
        answer, count = course_data.course_chat_answer(self.course['id'], student, '查看小明成绩')
        self.assertEqual(count, 1)
        self.assertIn('3.5', answer)
        self.assertIn('未提供满分', answer)
        self.assertIn('表达清楚', answer)
        course_data.change_batch(result['batch_id'], 'trash')
        self.assertEqual(course_data.course_profile(self.course['id'])['records'], [])
        with self.assertRaises(HTTPException):
            course_data.course_profile(self.course['id'], student)

    def test_advice_review_version_and_trashed_data(self):
        raw = '学号,姓名,成绩,满分\n01,小明,3.5,5\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        batch = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = course_data.course_profile(self.course['id'])['students'][0]['id']
        draft = course_advice.AdviceText(observation='本次得分3.5分', suggestion='核对本次题目', limitations='仅一次记录')
        review = course_advice.Review(decision='pass', explanation='符合现有记录')
        with patch('backend.course_advice.structured_review', side_effect=[(draft, 'test'), (review, 'test')]):
            item = course_advice.generate_advice(self.course['id'], course_advice.AdviceScope(student_id=student))
            item = course_advice.review_advice(item['id'], course_advice.Revision(revision=1))
        self.assertEqual(item['state'], 'reviewed')
        course_data.change_batch(batch['batch_id'], 'trash')
        with self.assertRaises(HTTPException):
            course_advice.confirm_advice(item['id'], course_advice.Revision(revision=1))

    def test_advice_edit_requires_new_review_before_confirmation(self):
        raw = '学号,姓名,成绩,满分\n01,小明,3.5,5\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = course_data.course_profile(self.course['id'])['students'][0]['id']
        draft = course_advice.AdviceText(observation='本次得分3.5分', suggestion='核对本次题目', limitations='仅一次记录')
        review = course_advice.Review(decision='pass', explanation='符合现有记录')
        with patch('backend.course_advice.structured_review', side_effect=[(draft, 'test'), (review, 'test'), (review, 'test')]):
            item = course_advice.generate_advice(self.course['id'], course_advice.AdviceScope(student_id=student))
            item = course_advice.review_advice(item['id'], course_advice.Revision(revision=1))
            item = course_advice.edit_advice(item['id'], course_advice.EditAdvice(revision=1, observation='观察3.5分', suggestion='核对题目', limitations='一次记录'))
            with self.assertRaises(HTTPException):
                course_advice.confirm_advice(item['id'], course_advice.Revision(revision=2))
            item = course_advice.review_advice(item['id'], course_advice.Revision(revision=2))
            item = course_advice.confirm_advice(item['id'], course_advice.Revision(revision=2))
        self.assertEqual(item['state'], 'confirmed')
        repeated = course_advice.confirm_advice(item['id'], course_advice.Revision(revision=2))
        self.assertEqual(repeated['confirmed_at'], item['confirmed_at'])

    def test_agent_reads_only_selected_student_and_course(self):
        raw = '学号,姓名,成绩,满分\n01,小明,3.5,5\n02,小红,4,5\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = next(s['id'] for s in course_data.course_profile(self.course['id'])['students'] if s['name'] == '小明')
        replies = [{'tool_calls':[{'id':'call1','function':{'name':'read_course_records','arguments':'{"class_name":"","activity":""}'}}]},
                   {'content':'小明本次得分3.5分。'}]
        with patch('backend.course_agent.complete_with_tools', side_effect=replies) as model, patch('backend.course_agent.model_name', return_value='test'):
            result = course_agent.run_course_agent(ChatRequest(question='分析成绩', course_id=self.course['id'], course_student_id=student), 'test')
        self.assertEqual(result['trace'][0]['count'], 1)
        payload = json.loads(model.call_args_list[1].args[1][-1]['content'])
        self.assertEqual(len(payload['records']), 1)
        self.assertEqual(payload['records'][0]['student_name'], '小明')

    def test_agent_discovery_scope_and_proposal_retry(self):
        from backend.main import confirm_proposal
        raw = '学号,姓名,成绩\n01,小明,3\n02,小明,4\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        batch = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        req = ChatRequest(question='查找小明', course_id=self.course['id'])
        found, _ = course_agent.execute_tool(req, 'discover_students', {'name': '小明'})
        self.assertEqual(len(found['students']), 2)
        student = found['students'][0]['id']
        scoped = ChatRequest(question='查看', course_id=self.course['id'], course_student_id=student)
        self.assertEqual(len(course_agent.execute_tool(scoped, 'discover_students', {'name': ''})[0]['students']), 1)
        with self.assertRaises(ValueError):
            course_agent.execute_tool(scoped, 'read_course_advice', {'student_id': found['students'][1]['id']})
        output, card = course_agent.execute_tool(scoped, 'propose_course_advice_generate', {'student_id': student})
        self.assertEqual(output['status'], 'needs_confirmation')
        self.assertEqual(course_advice.list_advice(self.course['id'], student), [])
        draft = course_advice.AdviceText(observation='得分3分', suggestion='核对题目', limitations='仅一次记录')
        result = confirm_proposal(card['id'])
        self.assertEqual(confirm_proposal(card['id'])['result'], result['result'])
        with store.db() as conn:
            job = store.get(conn, 'job', result['result']['run_id'])
        with patch('backend.course_advice.structured_review', side_effect=[ValueError('模型失败'), (draft, 'test')]):
            with self.assertRaises(ValueError):
                course_advice.run_advice_job(job)
            self.assertEqual(course_advice.list_advice(self.course['id'], student), [])
            course_advice.run_advice_job(job)
            course_advice.run_advice_job(job)
        self.assertEqual(len(course_advice.list_advice(self.course['id'], student)), 1)
        item = course_advice.list_advice(self.course['id'], student)[0]
        _, review_card = course_agent.execute_tool(scoped, 'propose_course_advice_review', {'student_id': student, 'advice_id': item['id']})
        course_data.change_batch(batch['batch_id'], 'trash')
        with self.assertRaises(HTTPException):
            confirm_proposal(review_card['id'])
        other = course_data.create_course(course_data.Course(name='历史'))
        with self.assertRaises((ValueError, HTTPException)):
            course_agent.execute_tool(ChatRequest(question='查看', course_id=other['id']), 'read_course_advice', {'student_id': student})

    def test_pagination_metadata_and_formal_export(self):
        raw = ('学号,姓名,活动,活动日期,题号,题目内容,课程指标,成绩,满分\n'
               '01,小明,练习,2026-10-01,1,阅读短文,理解,3,5\n'
               '01,小明,练习,2026-10-01,2,回答问题,表达,4,5\n').encode()
        parsed = course_data.parse('scores.csv', raw)
        self.assertEqual(parsed['issues'], [])
        batch = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(parsed['mapping']), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = course_data.course_profile(self.course['id'])['students'][0]['id']
        page = course_data.record_page(self.course['id'], student, limit=1)
        self.assertEqual(page['records'][0]['activity_date'], '2026-10-01')
        self.assertEqual(page['records'][0]['indicator'], '理解')
        self.assertEqual(page['statistics']['record_counts_by_kind']['question'], 2)
        self.assertEqual(page['statistics']['total_score_count'], 0)
        self.assertEqual(len(course_data.record_page(self.course['id'], student, offset=1, limit=1, version=page['version'])['records']), 1)
        draft = course_advice.AdviceText(observation='有两题记录', suggestion='复习练习', limitations='仅一次活动')
        review = course_advice.Review(decision='pass', explanation='记录支持')
        with patch('backend.course_advice.structured_review', side_effect=[(draft, 'test'), (review, 'test')]):
            item = course_advice.generate_advice(self.course['id'], course_advice.AdviceScope(student_id=student))
            item = course_advice.review_advice(item['id'], course_advice.Revision(revision=1))
            course_advice.confirm_advice(item['id'], course_advice.Revision(revision=1))
        self.assertEqual(len(course_advice.export_confirmed_advice(self.course['id'])['items']), 1)
        more = '学号,姓名,成绩\n01,小明,2\n'.encode()
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(course_data.parse('scores.csv', more)['mapping']), hashlib.sha256(more).hexdigest(), upload(more)))
        with self.assertRaises(HTTPException):
            course_data.record_page(self.course['id'], student, offset=1, version=page['version'])
        exported = course_advice.export_confirmed_advice(self.course['id'])
        self.assertEqual(exported['items'], [])
        self.assertEqual(exported['excluded_stale_or_invalid'], 1)
        self.assertTrue(course_data.parse('scores.csv', '学号,活动日期,成绩\n01,2026-02-30,1\n'.encode())['issues'])

    def test_queued_review_rejects_revision_change_and_deduplicates(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(course_data.parse('scores.csv', raw)['mapping']), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = course_data.course_profile(self.course['id'])['students'][0]['id']
        first = course_advice.queue_generation(self.course['id'], course_advice.AdviceScope(student_id=student))
        self.assertEqual(first['id'], course_advice.queue_generation(self.course['id'], course_advice.AdviceScope(student_id=student))['id'])
        draft = course_advice.AdviceText(observation='得3分', suggestion='复习', limitations='一次记录')
        with patch('backend.course_advice.structured_review', return_value=(draft, 'test')):
            course_advice.run_advice_job(first)
        item = course_advice.list_advice(self.course['id'], student)[0]
        job = course_advice.queue_review(self.course['id'], item['id'], course_advice.Revision(revision=1))
        course_advice.edit_advice(item['id'], course_advice.EditAdvice(revision=1, observation='观察', suggestion='复习', limitations='一次记录'))
        with self.assertRaises(ValueError):
            course_advice.run_advice_job(job)

    def test_saved_import_preview_scope_restore_and_confirm(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':course_data.parse('scores.csv', raw)['mapping'], 'wide_columns':[]}]}
        saved = asyncio.run(course_data.save_import_preview(self.course['id'], upload(raw), json.dumps(config), '一班'))
        self.assertEqual(saved['state'], 'preview')
        restored = course_data.get_import_preview(self.course['id'], saved['id'])
        self.assertEqual(restored['config'], config)
        self.assertEqual(restored['sheets'][0]['headers'][0], '学号')
        self.assertEqual(course_data.list_import_previews(self.course['id'])[0]['valid_count'], 1)
        other = course_data.create_course(course_data.Course(name='历史'))
        with self.assertRaises(HTTPException):
            course_data.get_import_preview(other['id'], saved['id'])
        result = asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()))
        self.assertEqual(asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices())), result)
        self.assertEqual(len(course_data.records(self.course['id'])), 1)
        self.assertEqual(course_data.get_import_preview(self.course['id'], saved['id'])['state'], 'imported')

    def test_saved_preview_detects_changed_identity(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':course_data.parse('scores.csv', raw)['mapping'], 'wide_columns':[]}]}
        saved = asyncio.run(course_data.save_import_preview(self.course['id'], upload(raw), json.dumps(config), '一班'))
        asyncio.run(course_data.import_file(self.course['id'], '一班', json.dumps(config), hashlib.sha256(raw).hexdigest(), upload(raw)))
        with self.assertRaises(HTTPException) as error:
            asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()))
        self.assertEqual(error.exception.status_code, 409)
        fresh = asyncio.run(course_data.repreview_saved_import(self.course['id'], saved['id'], json.dumps(config), '一班'))
        with self.assertRaises(HTTPException) as error:
            asyncio.run(course_data.confirm_import_preview(self.course['id'], fresh['id'], course_data.PreviewChoices()))
        self.assertEqual(error.exception.status_code, 422)

    def test_preview_recovers_after_import_before_status_update(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':course_data.parse('scores.csv', raw)['mapping'], 'wide_columns':[]}]}
        saved = asyncio.run(course_data.save_import_preview(self.course['id'], upload(raw), json.dumps(config), '一班'))
        original = course_data.import_file
        async def crash_after_import(*args, **kwargs):
            await original(*args, **kwargs)
            raise RuntimeError('simulated interruption')
        with patch('backend.course_data.import_file', side_effect=crash_after_import):
            with self.assertRaises(RuntimeError):
                asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()))
        self.assertEqual(course_data.get_import_preview(self.course['id'], saved['id'])['state'], 'confirming')
        recovered = asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()))
        self.assertTrue(recovered['duplicate'])
        self.assertEqual(len(course_data.batches(self.course['id'])), 1)

    def test_identity_change_between_confirmation_and_import_is_rejected(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':course_data.parse('scores.csv', raw)['mapping'], 'wide_columns':[]}]}
        saved = asyncio.run(course_data.save_import_preview(self.course['id'], upload(raw), json.dumps(config), '一班'))
        original = course_data.import_file
        async def competing_import(*args, **kwargs):
            other = '学号,姓名,成绩\n01,甲,4\n'.encode()
            await original(self.course['id'], '一班', json.dumps(config), hashlib.sha256(other).hexdigest(), upload(other))
            return await original(*args, **kwargs)
        with patch('backend.course_data.import_file', side_effect=competing_import):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()))
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(len(course_data.batches(self.course['id'])), 1)
        fresh = asyncio.run(course_data.repreview_saved_import(self.course['id'], saved['id'], json.dumps(config), '一班'))
        self.assertTrue(fresh['identities'][0]['candidates'])

    def test_simultaneous_preview_confirmation_has_one_batch(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        config = {'sheets': [{'sheet':'', 'mapping':course_data.parse('scores.csv', raw)['mapping'], 'wide_columns':[]}]}
        saved = asyncio.run(course_data.save_import_preview(self.course['id'], upload(raw), json.dumps(config), '一班'))
        async def confirm_twice():
            return await asyncio.gather(*(course_data.confirm_import_preview(self.course['id'], saved['id'], course_data.PreviewChoices()) for _ in range(2)))
        results = asyncio.run(confirm_twice())
        self.assertEqual(results[0]['batch_id'], results[1]['batch_id'])
        self.assertEqual(len(course_data.batches(self.course['id'])), 1)

    def test_course_filter_choices_exclude_other_courses_and_trashed_batches(self):
        raw = '学号,姓名,活动,成绩\n01,甲,阅读,3\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        batch = invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        other = course_data.create_course(course_data.Course(name='科学'))
        self.assertEqual(course_data.course_filters(other['id'])['students'], [])
        self.assertEqual(course_data.course_filters(self.course['id'])['activities'], ['阅读'])
        course_data.change_batch(batch['batch_id'], 'trash')
        self.assertEqual(course_data.course_filters(self.course['id'])['students'], [])
        course_data.change_batch(batch['batch_id'], 'restore')
        self.assertEqual(course_data.course_filters(self.course['id'])['classes'], ['一班'])

    def test_advice_worklist_is_course_scoped(self):
        raw = '学号,姓名,成绩\n01,甲,3\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        student = course_data.course_profile(self.course['id'])['students'][0]['id']
        draft = course_advice.AdviceText(observation='得3分', suggestion='复习', limitations='一次记录')
        with patch('backend.course_advice.structured_review', return_value=(draft, 'test')):
            item = course_advice.generate_advice(self.course['id'], course_advice.AdviceScope(student_id=student))
        self.assertEqual(course_advice.advice_worklist(self.course['id'])['items'][0]['id'], item['id'])
        other = course_data.create_course(course_data.Course(name='历史'))
        self.assertEqual(course_advice.advice_worklist(other['id'])['count'], 0)
        self.assertEqual(course_advice.advice_worklist(self.course['id'], state='confirmed')['count'], 0)

    def test_question_student_resolution_uses_course_and_class(self):
        raw = '学号,姓名,成绩\n01,小明,3\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        other = '学号,姓名,成绩\n02,小明,4\n'.encode()
        invoke(course_data.import_file(self.course['id'], '二班', json.dumps(mapping), hashlib.sha256(other).hexdigest(), upload(other)))
        resolved, candidates = course_agent.resolve_question_student(self.course['id'], '', '查看小明的成绩')
        self.assertEqual(resolved, '')
        self.assertEqual(len(candidates), 2)
        chosen, candidates = course_agent.resolve_question_student(self.course['id'], '', '查看二班小明的成绩')
        self.assertEqual(candidates, [])
        self.assertEqual(next(s['class_name'] for s in course_data.course_filters(self.course['id'])['students'] if s['id'] == chosen), '二班')
        self.assertEqual(course_agent.resolve_question_student(self.course['id'], chosen, '查看小明的成绩')[0], chosen)
        course = course_data.create_course(course_data.Course(name='科学'))
        with self.assertRaises(HTTPException):
            course_agent.resolve_question_student(course['id'], chosen, '查看小明的成绩')

    def test_class_scope_prevents_cross_class_reads_and_questions(self):
        raw = '学号,姓名,成绩\n01,小明,3\n'.encode()
        mapping = course_data.parse('scores.csv', raw)['mapping']
        invoke(course_data.import_file(self.course['id'], '一班', json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        other = '学号,姓名,成绩\n02,小红,4\n'.encode()
        invoke(course_data.import_file(self.course['id'], '二班', json.dumps(mapping), hashlib.sha256(other).hexdigest(), upload(other)))
        request = ChatRequest(question='查看记录', course_id=self.course['id'], course_class_name='一班')
        result, _ = course_agent.execute_tool(request, 'read_course_records', {'class_name':'', 'activity':''})
        self.assertEqual([row['student_name'] for row in result['records']], ['小明'])
        with self.assertRaises(HTTPException):
            course_agent.resolve_question_student(self.course['id'], '', '查看二班小红', '一班')
        with self.assertRaises(ValueError):
            course_agent.execute_tool(request, 'read_course_record_page', {'class_name':'二班','activity':'','offset':'0','version':''})

    def test_chat_returns_same_name_candidates_without_model(self):
        from backend.main import learning_chat
        for name, identifier in [('一班', '01'), ('二班', '02')]:
            raw = f'学号,姓名,成绩\n{identifier},小明,3\n'.encode()
            mapping = course_data.parse('scores.csv', raw)['mapping']
            invoke(course_data.import_file(self.course['id'], name, json.dumps(mapping), hashlib.sha256(raw).hexdigest(), upload(raw)))
        result = learning_chat(ChatRequest(question='查看小明成绩', course_id=self.course['id'], use_tools=True))
        self.assertEqual(result['cards'][0]['intent'], 'course_student')
        self.assertEqual(len(result['cards'][0]['options']), 2)
        self.assertEqual(result['trace'], [])
