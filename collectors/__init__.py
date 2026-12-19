"""站点采集器包。每个站点一个模块，均继承 collectors.base.BaseCollector。"""

from .base import BaseCollector, Article

__all__ = ["BaseCollector", "Article"]
