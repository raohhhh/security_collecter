import unittest
from unittest.mock import MagicMock, Mock, patch

from bs4 import BeautifulSoup

import config
from collectors.checkpoint import CheckPointCollector
from collectors.cellusys import CellusysCollector
from collectors.ptsecurity import PTSecurityCollector
from collectors.xz import XZCollector
from collectors.anquanke import AnquankeCollector


def html(text):
    return BeautifulSoup(text, 'html.parser')


@patch.object(config, 'DATA_DIR', MagicMock())
@patch.object(config, 'SINCE_DATE', '2025-9-30')
@patch.object(config, 'FETCH_DELAY', 0)
class CollectorTests(unittest.TestCase):
    def test_xz_beijing_date_and_duplicates(self):
        c = XZCollector({'url': 'https://xz.aliyun.com/'})
        row = {'id': 123, 'title': 'Title', 'pub_at': '2025-09-29T16:00:00Z'}
        c.fetch_json = Mock(side_effect=[{'items': [row]}, {'items': [row, {
            'id': 124, 'pub_at': '2025-09-29T15:59:59Z',
        }]}])
        articles = c.get_article_list()
        self.assertEqual([a.report_path for a in articles], ['xz/xz__123__2025-09-30.html'])
        self.assertEqual(c.fetch_json.call_args.kwargs['params']['page'], 2)
        c.get_soup = lambda url: html('<article class="article-body">Body</article><p>Related</p>')
        self.assertEqual(c.extract_article(articles[0]).content, 'Body')

    def test_anquanke_cursor_and_cutoff(self):
        c = AnquankeCollector({'url': 'https://www.anquanke.com/'})
        row = {'url': '/post/id/123', 'title': 'Title', 'time': '2025-09-30 01:02:03'}
        c.fetch_json = Mock(side_effect=[{'data': [row]}, {'data': [row, {
            'url': '/post/id/122', 'time': '2025-09-29 23:59:59',
        }]}])
        articles = c.get_article_list()
        self.assertEqual([a.report_path for a in articles], ['anquanke/anquanke__123__2025-09-30.html'])
        self.assertEqual(c.fetch_json.call_args.kwargs['params']['postDate'], row['time'])
        c.get_soup = lambda url: html('<div id="js-article">Body</div><p>Related</p>')
        self.assertEqual(c.extract_article(articles[0]).content, 'Body')

    def test_checkpoint_local(self):
        c = CheckPointCollector({'url': 'https://blog.checkpoint.com/security/'})
        page = Mock()
        page.read_bytes.return_value = b'''<link rel="canonical" href="https://blog.checkpoint.com/security/test/">
            <meta property="article:published_time" content="2026-01-01T10:00:00Z">
            <h1>Test</h1><div class="entry-content"><p>First</p><p>Second</p></div>'''
        with patch.object(config.DATA_DIR / c.name, 'glob', return_value=[page]):
            article = next(c.iter_articles())
        self.assertEqual(article.content, 'First\nSecond')

    def test_checkpoint_pages(self):
        c = CheckPointCollector({'url': 'https://blog.checkpoint.com/security/'})
        card = '<item><title>Title</title><link>https://blog.checkpoint.com/security/{0}</link><pubDate>{1}</pubDate></item>'
        pages = {
            c.url + 'feed/': card.format('one', 'Mon, 01 Dec 2025 12:00:00 +0000'),
            c.url + 'feed/?paged=2': card.format('two', '2025-09-30') + card.format('old', '2025-09-29'),
        }
        c.fetch = lambda url: '<rss version="2.0"><channel>' + pages[url] + '</channel></rss>'
        c.get_soup = lambda url: html('<div class="entry-content"><p>Body</p></div>')
        articles = c.get_article_list()
        self.assertEqual([a.published_date for a in articles], ['2025-12-01', '2025-09-30'])
        self.assertEqual(c.extract_article(articles[0]).content, 'Body')

    def test_checkpoint_challenge(self):
        c = CheckPointCollector({'url': 'https://blog.checkpoint.com/security/'})
        with patch.object(c.session, 'get') as get:
            get.return_value.status_code = 202
            with self.assertLogs(level='WARNING'):
                self.assertEqual(c.get_article_list(), [])
            self.assertTrue(c.access_paused)
            self.assertEqual(c.get_article_list(), [])
            get.assert_called_once()

    def test_pt_sections(self):
        first, second = 'https://example.org/intel/', 'https://example.org/analytics/'
        c = PTSecurityCollector({'url': first, 'analytics_url': second})
        pages = {
            first: '<article><a href="a"></a><h2>Title</h2><time>1 October 2025</time></article>'
                   '<ul data-testid="listing-pagination"><button disabled>1</button><button>2</button></ul>',
            first + '?page=2': '<article><a href="a/#part"></a><h2>Title</h2><time>1 October 2025</time></article>'
                               '<article><a href="c"></a><h2>Next</h2><time>30 September 2025</time></article>',
            second: '<article><a href="b"></a><h2>Report</h2><time>20 November 2025</time></article>',
            second + 'b/': '<meta property="article:published_time" content="2025-11-20"><main><h1>Report</h1><p>Body</p></main>',
        }
        c.get_soup = lambda url: html(pages[url])
        articles = c.get_article_list()
        self.assertEqual([a.url for a in articles], [second + 'b/', first + 'a/', first + 'c/'])
        self.assertIn('Body', c.extract_article(articles[0]).content)

    def test_cellusys_archive(self):
        c = CellusysCollector({'url': 'https://example.org/telecoms-conversation'})
        c.get_soup = lambda url: html('<script src="/assets/index-123.js"></script>')
        assets = {
            'https://example.org/assets/index-123.js': 'assets/libraryContent-abc.js',
            'https://example.org/assets/libraryContent-abc.js': (
                '{id:1,title:"A",contentType:"article",date:"8 Mar 26",slug:"one"},'
                '{id:2,title:"B",contentType:"article",date:"2025-01-30",slug:"two"},'
                '{id:3,title:"C",contentType:"video",date:"2026-03-08",slug:"three"}'
            ),
        }
        c.fetch = assets.get
        self.assertEqual([(a.title, a.published_date) for a in c.get_article_list()], [('A', '2026-03-08')])
