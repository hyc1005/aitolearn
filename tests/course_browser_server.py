"""Isolated browser acceptance service; never use with production data."""
import os
import threading

if os.environ.get('COURSE_ACCEPTANCE') != '1' or not os.environ.get('APP_DATA_DIR'):
    raise SystemExit('An isolated APP_DATA_DIR and COURSE_ACCEPTANCE=1 are required')

import uvicorn
from backend import course_advice, course_agent, jobs, main
import json


failures = set()

def model(schema, prompt, data, session, **kwargs):
    if schema is course_advice.AdviceText:
        name = data['course']['name']
        if name == '验收科学' and name not in failures:
            failures.add(name)
            raise ValueError('模拟模型服务失败')
        return schema(observation='样本记录显示本次得分。', suggestion='请核对练习并继续观察。', limitations='仅为有限样本。'), 'acceptance-fixture'
    if schema is course_advice.Review:
        return schema(decision='pass', explanation='样本内容可由教师核对。'), 'acceptance-fixture'
    raise ValueError('验收模型不支持此调用')

class FixtureSelection:
    def metadata(self):
        return {'connection_id': 'fixture', 'model_id': 'fixture', 'effort': 'default'}


def chat_model(provider, messages, session, **kwargs):
    tool_messages = [message for message in messages if message['role'] == 'tool']
    if not tool_messages:
        name, args = 'discover_students', {'name': ''}
    elif len(tool_messages) == 1:
        students = json.loads(tool_messages[-1]['content'])['students']
        name, args = 'propose_course_advice_generate', {'student_id': students[0]['id']}
    else:
        return {'content': '请核对课程建议。'}
    return {'role': 'assistant', 'tool_calls': [{'id': 'fixture-' + str(len(tool_messages)), 'type': 'function',
                            'function': {'name': name, 'arguments': json.dumps(args)}}]}

main.chat_selection = lambda *args: FixtureSelection()
original_learning_chat = main.learning_chat
def debug_chat(request):
    try:
        return original_learning_chat(request)
    except Exception:
        import traceback
        traceback.print_exc()
        raise
main.learning_chat = debug_chat
course_agent.complete_with_tools = chat_model
course_agent.model_name = lambda provider: 'acceptance-fixture'

@main.app.get('/__course_acceptance__')
def acceptance_identity():
    return {'token': os.environ['COURSE_ACCEPTANCE_TOKEN']}

# The app mounts the SPA at '/', so register the fixture identity before it.
main.app.router.routes.insert(0, main.app.router.routes.pop())

course_advice.structured_review = model
main.structured_review = model
threading.Thread(target=jobs.run, daemon=True).start()
uvicorn.run(main.app, host='127.0.0.1', port=int(os.environ['COURSE_ACCEPTANCE_PORT']), log_level='warning')
