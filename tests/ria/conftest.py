import pytest

from ria import model
from ria.context import Context


@pytest.fixture(scope="session")
def ctx():
    return Context.load()


@pytest.fixture(scope="session")
def results(ctx):
    return model.run(ctx)
