import inspect

from phoenix3.itick_collector import ItickCollector


def test_training_requires_an_explicit_output_directory():
    """Prevent accidental writes into the active inference model directory."""
    parameter = inspect.signature(ItickCollector.train_and_validate).parameters["output_dir"]
    assert parameter.default is inspect.Parameter.empty
