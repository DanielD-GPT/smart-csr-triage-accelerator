from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from azure.cosmos.aio import CosmosClient
from azure.identity.aio import DefaultAzureCredential, ManagedIdentityCredential
from azure.servicebus.aio import ServiceBusClient

from integrations.bus import ServiceBusInbox, SQLiteInbox
from integrations.cosmos_state import CosmosState
from integrations.sqlite_state import SQLiteState
from triage.settings import Settings
from triage.storage import StateStore


def credential(settings: Settings) -> ManagedIdentityCredential | DefaultAzureCredential:
    return (
        ManagedIdentityCredential(client_id=settings.azure_client_id)
        if settings.azure_client_id
        else DefaultAzureCredential()
    )


@asynccontextmanager
async def open_state(settings: Settings) -> AsyncIterator[StateStore]:
    if settings.backend == "local":
        state = SQLiteState(settings.local_db)
        await state.initialize()
        yield state
        return
    if settings.cosmos_endpoint is None:
        raise ValueError("COSMOS_ENDPOINT is required for Azure mode")
    async with (
        credential(settings) as identity,
        CosmosClient(str(settings.cosmos_endpoint), credential=identity) as client,
    ):
        yield CosmosState(client.get_database_client(settings.cosmos_database))


@asynccontextmanager
async def open_inbox(settings: Settings) -> AsyncIterator[SQLiteInbox | ServiceBusInbox]:
    async with AsyncExitStack() as stack:
        if settings.backend == "local":
            state = SQLiteState(settings.local_db)
            await state.initialize()
            yield SQLiteInbox(state)
            return
        if not settings.servicebus_namespace:
            raise ValueError("SERVICEBUS_NAMESPACE is required for Azure mode")
        identity = credential(settings)
        await stack.enter_async_context(identity)
        client = await stack.enter_async_context(
            ServiceBusClient(
                fully_qualified_namespace=settings.servicebus_namespace, credential=identity
            )
        )
        inbox = ServiceBusInbox(client, settings.servicebus_queue)
        try:
            yield inbox
        finally:
            await inbox.close()
