import unittest
from urllib.parse import parse_qs, urlparse

import name_generator


class _Response:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self): return '<div class="random-results"><span>Peťa</span> <b>Novák</b></div>'.encode()


class NameGeneratorTests(unittest.TestCase):
    def test_parser_preserves_unicode_and_combines_given_name_and_surname(self):
        self.assertEqual(name_generator.parse_generated_name('<div class="random-results"><span>Peťa</span> <b>Novák</b></div>'), 'Peťa Novák')

    def test_request_uses_feminine_random_full_name_parameters(self):
        captured = {}
        def opener(request, timeout):
            captured['url'] = request.full_url
            captured['timeout'] = timeout
            return _Response()
        self.assertEqual(name_generator.request_name('Latina', opener), 'Peťa Novák')
        params = parse_qs(urlparse(captured['url']).query)
        self.assertEqual(params['gender'], ['f'])
        self.assertEqual(params['randomsurname'], ['yes'])
        self.assertEqual(params['sets'], ['1'])
        self.assertEqual(params['usage_spa'], ['1'])
        self.assertEqual(captured['timeout'], 25)

    def test_every_app_race_has_a_name_pool(self):
        import appearance
        self.assertEqual(set(appearance.RACES), set(name_generator.CATEGORY_USAGE))


if __name__ == '__main__':
    unittest.main()
