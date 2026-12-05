import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage


def test_default_storage_refuses_local_files():
    with pytest.raises(NotImplementedError, match="object storage"):
        default_storage.save("x.txt", ContentFile(b"hi"))
