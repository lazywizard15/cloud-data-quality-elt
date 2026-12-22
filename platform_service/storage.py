import os
from pathlib import Path

class LocalStorage:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key):
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid storage key")
        return path

    def put(self, key, data):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(data)

    def get(self, key):
        return self.path(key).read_bytes()

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)

class AzureStorage:
    def __init__(self, account_url, container, credential=None):
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient
        service = BlobServiceClient(account_url, credential=credential or DefaultAzureCredential())
        self.container = service.get_container_client(container)

    def put(self, key, data):
        self.container.upload_blob(name=key, data=data, overwrite=False)

    def get(self, key):
        return self.container.download_blob(key).readall()

    def delete(self, key):
        self.container.delete_blob(key)

def storage_from_env():
    if os.getenv("AZURE_STORAGE_ACCOUNT_URL"):
        return AzureStorage(os.environ["AZURE_STORAGE_ACCOUNT_URL"], os.getenv("AZURE_STORAGE_CONTAINER", "datasets"))
    return LocalStorage(os.getenv("DQ_STORAGE_DIR", "data/platform"))
