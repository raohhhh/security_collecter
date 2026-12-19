import logging
import time

import feedparser
import requests
from bs4 import BeautifulSoup

import config
from .base import Article, BaseCollector, to_date


class CheckPointCollector(BaseCollector):
    name = 'checkpoint'
    access_paused = False
    _last_request = None

    def fetch(self, url):
        if self.access_paused:
            return None
        if self._last_request is not None:
            time.sleep(max(0, 12 - (time.monotonic() - self._last_request)))
        try:
            response = self.session.get(url, timeout=config.REQUEST_TIMEOUT)
            self._last_request = time.monotonic()
            if response.status_code in (202, 403, 429) or not response.content:
                self.access_paused = True
                logging.warning('[checkpoint] HTTP %s (%s), paused until next run: %s',
                                response.status_code, response.headers.get('x-amzn-waf-action', 'empty/denied'), url)
                return None
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            logging.warning('[checkpoint] %s', exc)
            return None

    def get_article_list(self):
        return list(self.iter_articles())

    def iter_articles(self):
        # Process each RSS page before requesting the next one. A paused run
        # can then resume via the existing analyzed URL store.
        cutoff = to_date(config.SINCE_DATE)
        seen = set()
        for path in (config.DATA_DIR / self.name).glob('*.html'):
            soup = BeautifulSoup(path.read_bytes(), 'lxml')
            link = soup.select_one('link[rel=canonical][href]')
            stamp = soup.select_one('meta[property="article:published_time"][content]')
            url = link['href'] if link else ''
            date = to_date(stamp['content']) if stamp else None
            if not url.startswith(self.url) or not date or not soup.h1:
                logging.warning('[checkpoint] Invalid article metadata: %s', path)
                continue
            if url in seen or (cutoff and date < cutoff):
                continue
            article = Article(site=self.name, url=url, title=soup.h1.get_text(' ', strip=True),
                              published_date=date.isoformat())
            self._parse_article(article, soup)
            if article.content:
                seen.add(url)
                yield article
        previous = None
        number = 1
        while not self.access_paused:
            page = self.url + 'feed/' + (f'?paged={number}' if number > 1 else '')
            raw = self.fetch(page)
            if not raw:
                break
            entries = feedparser.parse(raw).entries
            if not entries:
                logging.warning('[checkpoint] Empty or invalid RSS: %s', page)
                break
            links = tuple(entry.get('link', '') for entry in entries)
            if links == previous:
                break
            previous = links
            for entry in entries:
                if self.access_paused:
                    return
                url = entry.get('link', '')
                if not url.startswith('https://blog.checkpoint.com/') or url in seen:
                    continue
                date = to_date(entry.get('published', ''))
                if not date:
                    continue
                if cutoff and date < cutoff:
                    return
                seen.add(url)
                yield Article(
                    site=self.name, url=url, title=self.clean_title(entry.get('title', '')),
                    published_date=date.isoformat(), author=entry.get('author', ''),
                    original_tags=[tag.term for tag in entry.get('tags', [])],
                )
            number += 1

    def extract_article(self, article):
        soup = self.get_soup(article.url)
        if soup:
            self._parse_article(article, soup)
        return article

    def _parse_article(self, article, soup):
        body = soup.select_one('.entry-content')
        if body:
            columns = body.select('.single-column-right')
            article.content = '\n'.join(self.extract_text(col) for col in columns or [body])
        author = soup.select_one('.author-name, .post__author, [rel=author]')
        if author:
            article.author = author.get_text(' ', strip=True)
