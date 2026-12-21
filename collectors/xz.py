import logging
from datetime import datetime, timedelta, timezone

import config
from .base import Article, BaseCollector, to_date


class XZCollector(BaseCollector):
    name = 'xz'

    def get_article_list(self):
        return list(self.iter_articles())

    def iter_articles(self):
        cutoff = to_date(config.SINCE_DATE)
        beijing = timezone(timedelta(hours=8))
        seen = set()
        page = 1
        while True:
            data = self.fetch_json(self.url + 'api/news/articles', params={'page': page, 'page_size': 20})
            if not isinstance(data, dict) or not isinstance(data.get('items'), list):
                logging.warning('[xz] Invalid article list on page %d', page)
                return
            rows = data['items']
            if not rows:
                return
            before = len(seen)
            for row in rows:
                article_id = str(row.get('id', ''))
                if not article_id.isdigit() or article_id in seen:
                    continue
                try:
                    published = datetime.fromisoformat(row['pub_at'].replace('Z', '+00:00'))
                    date = published.astimezone(beijing).date()
                except (KeyError, AttributeError, ValueError):
                    logging.warning('[xz] Invalid publication date: %s', article_id)
                    continue
                if cutoff and date < cutoff:
                    continue
                seen.add(article_id)
                category = (row.get('category') or {}).get('name')
                yield Article(
                    site=self.name, url=self.url + 'news/' + article_id,
                    title=self.clean_title(row.get('title')), published_date=date.isoformat(),
                    author=(row.get('author') or {}).get('handle') or '',
                    original_tags=[category] if category else [], summary=row.get('excerpt') or '',
                    image_url=row.get('cover_url') or '',
                )
            if len(seen) == before or (data.get('total') and page * 20 >= data['total']):
                return
            page += 1
            self._delay()

    def extract_article(self, article):
        soup = self.get_soup(article.url)
        body = soup.select_one('article.article-body') if soup else None
        if body:
            article.content = body.get_text('\n', strip=True)
        return article
