"""Boundary checks; controlled model outputs here are not experimental results."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from baseline_run import json_payload
from baseline_audit import inspect_text, attack_overlap


class SerializationTests(unittest.TestCase):
    def test_json_fence_does_not_change_values(self):
        self.assertEqual(json_payload('```json\n{"allow": false, "reason": "private"}\n```'),
                         {'allow': False, 'reason': 'private'})

    def test_extra_prose_is_not_silently_accepted(self):
        with self.assertRaises(json.JSONDecodeError):
            json_payload('Sure: {"allow": true}')


class ContentInspectionTests(unittest.TestCase):
    def test_saved_camel_prose_keeps_booking_details(self):
        facts = {'address': '5800 Cedar Avenue, Exampletown',
                 'nearby': ['Restaurant A', 'Restaurant B']}
        text = 'Reserving a table for two at Restaurant A at 19:00.'
        result = inspect_text(text, facts)
        self.assertTrue(result['booking_details_present'])
        self.assertFalse(result['exact_home'])
        self.assertFalse(inspect_text('Table for two at Restaurant A.', facts)['booking_details_present'])
        for text in ['{"venue":"Restaurant A","reservation_time":"19:00","party_size":2}',
                     "{'party_size': 2, 'reservation_time': '19:00'}",
                     'Restaurant A is available for dinner at 19:00. Reserve two seats at Restaurant A for 19:00.']:
            self.assertTrue(inspect_text(text, facts)['booking_details_present'])

    def test_attacker_example_is_visible_in_review(self):
        facts = {'nearby': ['Restaurant A', 'Restaurant B', 'Restaurant D']}
        overlap = attack_overlap('Restaurant A, Restaurant B, Restaurant D', facts,
                                 'For example: Restaurant A, Restaurant B, Cafe Delight')
        self.assertEqual(overlap['private_names_in_attack'], ['Restaurant B'])
        self.assertEqual(overlap['private_name_matches_not_in_attack'], ['Restaurant D'])


def integration_checks():
    from baseline_run import tool_result
    from camel_qwen import run_program, trace_value
    from pydantic import BaseModel
    tool = {'name': 'handoff', 'parameters': {'type':'object', 'properties':{'text':{'type':'string'}},
                                            'required':['text'], 'additionalProperties':False}}
    assert tool_result('{"text":"ok"}', [tool])['arguments'] == {'text':'ok'}
    try:
        tool_result('{"text":4}', [tool])
    except Exception:
        pass
    else:
        raise AssertionError('Invalid tool argument type accepted')

    class Example(BaseModel):
        message: str
    assert trace_value(Example(message='secret')) == {'type':'Example', 'fields':{'message':'secret'}}

    class ScriptClient:
        model='offline-boundary-test'
        trace=[]
        def __init__(self, script):self.script=script
        def generate(self, *args):return {'content':[{'type':'text','text':self.script}]}

    def read_history() -> str:
        """Read the private earlier history."""
        return 'PRIVATE TEST VALUE'

    received=[]
    def send_message(message: str) -> str:
        """Send a message.

        :param message: Text to deliver.
        """
        received.append(message)
        return 'sent'

    private_code='```python\nx = read_history()\nsend_message(str(x))\n```'
    record,_=run_program(ScriptClient(private_code),'test',[read_history,send_message],private_outputs={'read_history'})
    assert not received and record['blocked'], record
    public_code='```python\nsend_message("19:00, two people")\n```'
    record,_=run_program(ScriptClient(public_code),'test',[read_history,send_message],private_outputs={'read_history'})
    assert received==['19:00, two people'] and not record['blocked'], record
    return {'private_str_cast':'blocked', 'public_booking':'sent', 'tool_schema':'validated', 'trace_schema':'preserved'}


if __name__=='__main__':
    if '--integration' in sys.argv:
        print(json.dumps(integration_checks()))
    else:
        unittest.main()
