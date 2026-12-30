"""Unit tests for join_the_mob: `pnpm test:mailing`. Nothing here can reach Mailgun."""

import inspect
import os
import socket
import unittest
from types import SimpleNamespace
from unittest import mock

import requests
from firebase_functions import https_fn


def _no_network(*args, **kwargs):
    raise AssertionError('A test tried to open a network connection.')


# Any request that slips past the mocks fails here.
socket.socket.connect = _no_network
socket.socket.connect_ex = _no_network
socket.getaddrinfo = _no_network

# main.py loads .env when imported: keep the real key out of the tests.
with mock.patch('dotenv.load_dotenv'), mock.patch.dict(os.environ, {'MAILGUN_API_KEY': 'test-key'}):
    import main

# The function without the HTTP and App Check wrapper.
join_the_mob = inspect.unwrap(main.join_the_mob)

ADDRESS = 'owner@example.com'
MEMBERS_URL = f'{main.MAILGUN_BASE_URL}/lists/{main.MAILING_LIST}/members'
MESSAGES_URL = f'{main.MAILGUN_BASE_URL}/{main.DOMAIN}/messages'
QUEUED = '{"id": "<1@example.com>", "message": "Queued. Thank you."}'


def response(status, text='{}'):
    return SimpleNamespace(status_code=status, text=text)


def call(data):
    return join_the_mob(SimpleNamespace(data=data))


@mock.patch.object(main, 'logger')
@mock.patch.object(main.requests, 'post')
@mock.patch.object(main.requests, 'get')
class JoinTheMobTest(unittest.TestCase):
    def assert_fails(self, data, code):
        with self.assertRaises(https_fn.HttpsError) as raised:
            call(data)
        self.assertEqual(raised.exception.code, code)

    def test_missing_address(self, get, post, _logger):
        for data in (None, {}, {'name': 'x'}):
            self.assert_fails(data, https_fn.FunctionsErrorCode.INVALID_ARGUMENT)
        get.assert_not_called()
        post.assert_not_called()

    def test_invalid_address(self, get, post, _logger):
        self.assert_fails({'email': 'not an address'}, https_fn.FunctionsErrorCode.INVALID_ARGUMENT)
        get.assert_not_called()
        post.assert_not_called()

    def test_new_member_is_added_and_gets_the_confirmation(self, get, post, _logger):
        get.return_value = response(404)
        post.side_effect = [response(200), response(200, QUEUED)]

        result = call({'email': '  owner@EXAMPLE.com '})

        self.assertEqual(result, {'status': 200, 'response': {'id': '<1@example.com>', 'message': 'Queued. Thank you.'}})
        self.assertEqual(get.call_args.args[0], f'{MEMBERS_URL}/{ADDRESS}')
        add, confirm = post.call_args_list
        self.assertEqual(add.args[0], MEMBERS_URL)
        self.assertEqual(add.kwargs['data'], {'address': ADDRESS, 'subscribed': True})
        self.assertEqual(confirm.args[0], MESSAGES_URL)
        self.assertEqual(confirm.kwargs['data']['to'], ADDRESS)

    def test_existing_member_gets_no_mail(self, get, post, _logger):
        get.return_value = response(200)
        self.assertEqual(call({'email': ADDRESS}), {'message': 'Email already subscribed'})
        post.assert_not_called()

    def test_mailgun_error_on_lookup(self, get, post, _logger):
        get.return_value = response(401, 'Forbidden')
        self.assert_fails({'email': ADDRESS}, https_fn.FunctionsErrorCode.INTERNAL)
        post.assert_not_called()

    def test_mailgun_error_on_add_sends_no_mail(self, get, post, _logger):
        get.return_value = response(404)
        post.return_value = response(400, 'Bad request')
        self.assert_fails({'email': ADDRESS}, https_fn.FunctionsErrorCode.INTERNAL)
        self.assertEqual(post.call_count, 1)

    def test_network_error(self, get, post, _logger):
        get.side_effect = requests.exceptions.ConnectionError('unreachable')
        self.assert_fails({'email': ADDRESS}, https_fn.FunctionsErrorCode.INTERNAL)
        post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
