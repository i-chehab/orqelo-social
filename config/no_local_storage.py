"""Django's default file storage, made to refuse.

Media lives only in S3-compatible object storage (AWS S3, Cloudflare R2,
Backblaze B2, MinIO...) through apps/posts/storage.py. Nothing may be saved
on the server's disk, so any code that reaches for Django's default storage
fails loudly instead of quietly writing to the container.
"""
from django.core.files.storage import Storage


class NoLocalStorage(Storage):
    MESSAGE = "Files go to object storage via apps/posts/storage.py, never to local disk."

    def _open(self, name, mode="rb"):
        raise NotImplementedError(self.MESSAGE)

    def _save(self, name, content):
        raise NotImplementedError(self.MESSAGE)

    def exists(self, name):
        return False

    def url(self, name):
        raise NotImplementedError(self.MESSAGE)

    def delete(self, name):
        raise NotImplementedError(self.MESSAGE)

    def size(self, name):
        raise NotImplementedError(self.MESSAGE)
