from app.core.errors import AppError
from app.outputs.contracts import FileOutput, OutputInfo
from app.outputs.novel import NovelOutput
from app.services.output_data import OutputForm

_FILE_OUTPUTS: dict[OutputForm, FileOutput] = {}
_OUTPUTS: dict[OutputForm, OutputInfo] = {}


def _register(info: OutputInfo, renderer: FileOutput | None = None) -> None:
    if info.id in _OUTPUTS:
        raise ValueError(f"Duplicate output module: {info.id}")
    _OUTPUTS[info.id] = info
    if renderer is not None:
        _FILE_OUTPUTS[info.id] = renderer


_novel = NovelOutput()
_register(_novel.info, _novel)
# T5 supplies the renderer. Register the form without advertising a download.
_register(
    OutputInfo(
        id="screenplay",
        inputs=("scenes", "layout"),
        text_format="screenplay",
        capabilities=(),
    )
)


def output_modules() -> list[OutputInfo]:
    return list(_OUTPUTS.values())


def file_output(form: OutputForm) -> FileOutput:
    output = _FILE_OUTPUTS.get(form)
    if output is None:
        raise AppError("not_found", 404)
    return output
