import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


class AgentHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'PARTY_AGENT_DATA_DIR': self.tmp.name, 'PARTY_AGENT_DB_PATH': str(Path(self.tmp.name) / 'history.sqlite')})
        self.env.start()
        file = Path(__file__).resolve().parents[3] / 'project/university-party-ai/agent/server.py'
        spec = importlib.util.spec_from_file_location('party_agent_test', file)
        self.agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.agent)
        self.agent.save_model({'baseUrl': 'https://example.test/v1', 'model': 'test', 'apiKey': 'not-real'})

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_history_context_and_database_reopen(self):
        agent = self.agent
        refs = [{'knowledge_title': '测试文档', 'content': '测试依据'}]
        calls = []
        def model_call(url, body, *args):
            calls.append(body)
            return {'choices': [{'message': {'content': '回答【资料1】'}, 'finish_reason': 'stop'}]}
        with mock.patch.object(agent, 'knowledge_search', return_value=refs) as search, mock.patch.object(agent, 'call', side_effect=model_call):
            session = agent.create_session('kb-1')
            agent.answer({'query': '第一个问题', 'knowledgeBaseId': 'kb-1', 'sessionId': session['id']})
            agent.answer({'query': '这个呢？', 'knowledgeBaseId': 'kb-1', 'sessionId': session['id']})
            self.assertIn('第一个问题', search.call_args.args[0])
            self.assertTrue(any(m['content'] == '第一个问题' for m in calls[-1]['messages']))
        saved = agent.read_session(session['id'])
        self.assertEqual(saved['title'], '第一个问题')
        self.assertEqual(len(saved['messages']), 4)
        self.assertEqual(saved['messages'][1]['references'][0]['knowledge_title'], '测试文档')
        with self.assertRaisesRegex(ValueError, '其他知识库'):
            agent.answer({'query':'问题','knowledgeBaseId':'kb-2','sessionId':session['id']})

    def test_failed_question_is_saved_but_not_context(self):
        agent = self.agent
        session = agent.create_session('kb-1')
        with mock.patch.object(agent, 'knowledge_search', side_effect=ValueError('检索失败')):
            with self.assertRaisesRegex(ValueError, '检索失败'):
                agent.answer({'query':'失败的问题','knowledgeBaseId':'kb-1','sessionId':session['id']})
        saved = agent.read_session(session['id'])
        self.assertEqual([x['status'] for x in saved['messages']], ['failed', 'failed'])


if __name__ == '__main__':
    unittest.main()
