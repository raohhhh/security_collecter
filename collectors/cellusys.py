import json
import re
from urllib.parse import urljoin

import config
from .base import Article, BaseCollector, to_date


class CellusysCollector(BaseCollector):
    name = 'cellusys'

    def get_article_list(self):
        # The rendered page contains only the first batch. Read the public
        # library metadata as text, without executing the site's JavaScript.
        soup = self.get_soup(self.url)
        script = soup.select_one('script[src*="/assets/index-"]') if soup else None
        if not script:
            return []
        index = self.fetch(urljoin(self.url, script['src']))
        asset = re.search(r'assets/libraryContent-[\w-]+\.js', index or '')
        if not asset:
            raise ValueError('Cellusys library asset not found')
        library = self.fetch(urljoin(self.url, '/' + asset.group()))
        cutoff = to_date(config.SINCE_DATE)
        articles = {}
        for record in (library or '').split('{id:')[1:]:
            fields = {k: json.loads(v) for k, v in re.findall(
                r',([a-zA-Z]+):("(?:[^"\\]|\\.)*")', record.split('}', 1)[0]
            )}
            if fields.get('contentType') != 'article' or fields.get('status') == 'placeholder':
                continue
            raw = re.sub(r'^(\d{1,2} [A-Za-z]{3} )(\d{2})$', r'\g<1>20\2', fields.get('date', ''))
            date = to_date(raw)
            slug = fields.get('slug')
            if fields.get('topic') == 'Careers' and 'engineer' in (slug or ''):
                continue
            if not date or (cutoff and date < cutoff) or not slug or fields.get('pdfUrl'):
                continue
            url = urljoin(self.url + '/', fields.get('customUrl') or slug)
            if not url.startswith(self.url + '/'):
                continue
            articles[url] = Article(
                site=self.name, url=url, title=fields.get('title', ''),
                published_date=date.isoformat(), author=fields.get('author', ''),
                summary=fields.get('excerpt', ''),
                original_tags=[fields['topic']] if fields.get('topic') else [],
            )
        return sorted(articles.values(), key=lambda a: a.published_date, reverse=True)

    def extract_article(self, article):
        soup = self.get_soup(article.url)
        if soup:
            body = soup.select_one('main .prose')
            if body:
                article.content = self.extract_text(body)
            if soup.h1:
                article.title = soup.h1.get_text(' ', strip=True)
        return article
