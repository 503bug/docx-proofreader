"""文档校对：检查 Word 文档中的错别字、病句与用词不当。"""
from .checker import check_document, check_text
from .models import CheckResult, Issue, Paragraph

__version__ = "1.2.0"
__all__ = ["check_document", "check_text", "CheckResult", "Issue", "Paragraph"]
