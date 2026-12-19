import hashlib
import logging
import re
import ssl
from urllib.parse import urljoin, urlsplit

import requests
import urllib3
from bs4 import BeautifulSoup

import config
from .base import Article, BaseCollector, to_date


def published(node):
    stamp = node.select_one('meta[property="article:published_time"], meta[itemprop=datePublished], time')
    if stamp:
        date = to_date(stamp.get('datetime') or stamp.get('content') or stamp.get_text(strip=True))
        if date:
            return date
    match = re.search(r'\b(?:\d{1,2} [A-Za-z]+ \d{4}|[A-Za-z]+ \d{1,2}, \d{4}|'
                      r'\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})\b', node.get_text(' ', strip=True))
    return to_date(match.group()) if match else None


class PTSecurityCollector(BaseCollector):
    name = 'ptsecurity'
    _pool = None
    access_paused = False

    def fetch(self, url):
        if self.access_paused or urlsplit(url).netloc != 'global.ptsecurity.com' or not url.startswith('https://'):
            return None
        try:
            if self._pool is None:
                # Trust this CA only for PT, never for API calls or other sites.
                ca = requests.get('https://gu-st.ru/content/Other/doc/russian_trusted_root_ca.cer',
                                  timeout=config.REQUEST_TIMEOUT)
                ca.raise_for_status()
                der = ssl.PEM_cert_to_DER_cert(ca.text)
                if hashlib.sha256(der).hexdigest() != 'd26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31':
                    raise ValueError('Unexpected Russian Trusted Root CA fingerprint')
                context = ssl.create_default_context()
                context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
                self._pool = urllib3.PoolManager(ssl_context=context, retries=False)
            response = self._pool.request('GET', url, headers=config.REQUEST_HEADERS,
                                          timeout=config.REQUEST_TIMEOUT, redirect=False)
            if response.status == 200:
                return response.data.decode('utf-8', errors='replace')
            if response.status in (403, 429):
                self.access_paused = True
            logging.warning('[ptsecurity] HTTP %s %s: %s', response.status, url, response.data[:100])
        except (requests.RequestException, urllib3.exceptions.HTTPError, ValueError, OSError) as exc:
            logging.error('[ptsecurity] HTTPS failed: %s', exc)
            self.access_paused = True
        return None

    def get_article_list(self):
        articles = {}
        cutoff = to_date(config.SINCE_DATE)
        for path in (config.DATA_DIR / 'ptsecurity').glob('*.html'):
            soup = BeautifulSoup(path.read_bytes(), 'lxml')
            canonical = soup.select_one('link[rel=canonical][href]')
            if not canonical:
                logging.warning('[ptsecurity] Missing canonical URL: %s', path)
                continue
            url = urljoin(self.url, canonical['href']).replace('https://positechglobal.com/', 'https://global.ptsecurity.com/')
            if not url.startswith('https://global.ptsecurity.com/en/research/'):
                continue
            article = self._parse_article(Article(site=self.name, url=url), soup)
            date = to_date(article.published_date)
            if date and (not cutoff or date >= cutoff) and article.content:
                articles[url] = article
        for section in (self.url, self.cfg['analytics_url']):
            page = section
            number = 1
            while not self.access_paused:
                soup = self.get_soup(page)
                if not soup:
                    break
                dates = []
                for card in soup.select('article'):
                    link = card.select_one('a[href]')
                    title = card.select_one('h2, h3')
                    date = published(card)
                    if not link or not title or not date:
                        continue
                    url = urljoin(section, link['href'].split('#')[0].split('?')[0]).rstrip('/') + '/'
                    if not url.startswith(section) or url == section:
                        continue
                    dates.append(date)
                    if url not in articles and (not cutoff or date >= cutoff):
                        articles[url] = Article(site=self.name, url=url, title=title.get_text(' ', strip=True),
                                                published_date=date.isoformat())
                if not dates:
                    logging.warning('[ptsecurity] No dated articles: %s', page)
                    break
                buttons = soup.select('[data-testid=listing-pagination] button')
                active = next((b.text.strip() for b in buttons if b.has_attr('disabled')), None)
                if (cutoff and max(dates) < cutoff) or active != str(number) or not any(
                        b.text.strip() == str(number + 1) for b in buttons):
                    break
                number += 1
                page = f'{section}?page={number}'
                self._delay()
        return sorted(articles.values(), key=lambda a: a.published_date, reverse=True)

    def extract_article(self, article):
        soup = self.get_soup(article.url)
        if not soup:
            return article
        return self._parse_article(article, soup)

    def _parse_article(self, article, soup):
        if soup.h1:
            article.title = soup.h1.get_text(' ', strip=True)
        if not article.published_date:
            stamp = soup.select_one('meta[property="article:published_time"], meta[itemprop=datePublished]')
            date = to_date(stamp.get('content', '')) if stamp else None
            if not date:
                header = soup.select_one('article header, main header, [class*=date], time')
                if header:
                    date = to_date(header.get('datetime', '')) or published(header)
            if date:
                article.published_date = date.isoformat()
        article.original_tags = [a.get_text(strip=True) for a in soup.select('a[rel=tag], .tags a')]
        body = soup.select_one('article') or soup.select_one('.article-content, .article__content, .text-content, main')
        if body:
            article.content = self.extract_text(body)
        return article
