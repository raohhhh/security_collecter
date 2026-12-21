import logging
import re

import config
from .base import Article, BaseCollector, to_date


class AnquankeCollector(BaseCollector):
    name = 'anquanke'

    def get_article_list(self):
        return list(self.iter_articles())

    def iter_articles(self):
        cutoff = to_date(config.SINCE_DATE)
        seen = set()
        params = {'pageSize': 50, 'includeSticky': 0}
        while True:
            data = self.fetch_json(self.url + 'api/home/articles', params=params)
            if not isinstance(data, dict) or data.get('errno') or not isinstance(data.get('data'), list):
                logging.warning('[anquanke] Invalid article list: %s', params)
                return
            rows = data['data']
            if not rows:
                return
            before = len(seen)
            for row in rows:
                path = row.get('url') or ''
                if not re.fullmatch(r'/post/id/\d+', path) or path in seen:
                    continue
                date = to_date(row.get('time'))
                if not date or (cutoff and date < cutoff):
                    continue
                seen.add(path)
                yield Article(
                    site=self.name, url=self.url.rstrip('/') + path,
                    title=self.clean_title(row.get('title')), published_date=date.isoformat(),
                    author=row.get('author') or '', summary=row.get('desc') or '',
                    original_tags=[t for t in row.get('tags') or [] if isinstance(t, str)],
                    image_url=row.get('cover') or '',
                )
            # The site's load-more cursor is a local timestamp, not a page number.
            cursor = rows[-1].get('time')
            if not cursor or cursor == params.get('postDate') or len(seen) == before:
                return
            params = {'pageSize': 50, 'postDate': cursor}
            self._delay()

    def extract_article(self, article):
        soup = self.get_soup(article.url)
        body = soup.select_one('#js-article') if soup else None
        if body:
            article.content = body.get_text('\n', strip=True)
        return article
