from collections.abc import Callable

import pytest
from sqlalchemy import (
    MetaData,
    Table,
    column,
    extract,
    literal,
    literal_column,
    select,
    table,
    text,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.sql import expression
from sqlalchemy.sql.elements import ClauseElement, quoted_name

from app.core.ownership import unscoped
from app.db.models import Project
from app.db.session import make_session_factory


# Keep the architect's list of raw SQL forms and exercise the session listener
# before SQL reaches either database. These statements contain only test data.
@pytest.mark.parametrize(
    ("statement", "message"),
    [
        (lambda: text("SELECT 1"), "Textual SQL"),
        (lambda: select(literal_column("1")), "Textual SQL"),
        (lambda: select(column("1", is_literal=True)), "Textual SQL"),
        (lambda: select(table("sample", column("id"))), "unmapped tables"),
        (lambda: select(table("projects", column("id")).c.id), "unmapped tables"),
        (lambda: select(Table("projects", MetaData())), "unmapped tables"),
        (lambda: select(column("sample")), "Hand-built SQL columns"),
        (lambda: select(literal(1)).prefix_with("DISTINCT"), "prefixes"),
        (lambda: select(literal(1)).suffix_with("sample"), "suffixes"),
        (
            lambda: select(select(literal(1)).suffix_with("sample").subquery()),
            "suffixes",
        ),
        (lambda: select(literal(1)).with_statement_hint("sample"), "hints"),
        (lambda: select(Project).with_hint(Project.__table__, "sample"), "hints"),
        (lambda: update(Project).prefix_with("sample"), "prefixes"),
        (lambda: select(literal(1).op("=")(1)), "Custom SQL operators"),
        (lambda: select(literal(1).bool_op("=")(1)), "Custom SQL operators"),
        (
            lambda: select(literal(1).label(quoted_name("sample", quote=False))),
            "unquoted SQL names",
        ),
        (lambda: select(extract("year", Project.created_at)), "Textual SQL"),
    ],
)
async def test_raw_sql_forms_require_unscoped_access(
    engine: AsyncEngine, statement: Callable[[], ClauseElement], message: str
) -> None:
    async with make_session_factory(engine)() as session:
        with pytest.raises(RuntimeError, match=message):
            await session.execute(statement())


async def test_structured_select_and_explicit_sql_bypass(engine: AsyncEngine) -> None:
    async with make_session_factory(engine)() as session:
        assert await session.scalar(select(literal(1)).where(literal(2) > 1)) == 1
        with unscoped("test a content-free SQL literal"):
            assert await session.scalar(select(literal_column("1"))) == 1


async def test_select_into_requires_unscoped_access(engine: AsyncEngine) -> None:
    if not hasattr(expression.Select, "into"):
        pytest.skip("SQLAlchemy does not provide Select.into")
    async with make_session_factory(engine)() as session:
        with pytest.raises(RuntimeError, match="SQL schema statements"):
            await session.execute(select(literal(1)).into("sample"))


# Reviewed public factories and expression types from sqlalchemy.sql.expression.
# Additions require reading the compiler path. This inventory detects additions
# to the exposed names, not compiler changes under an existing name.
REVIEWED_FACTORIES = frozenset(
    """
    AggregateOrderBy Alias AliasedReturnsRows BinaryExpression BindParameter
    BooleanClauseList CTE Case Cast ClauseElement ClauseList CollectionAggregate
    ColumnClause ColumnElement CompoundSelect DMLTargetCopy Delete Exists
    ExpressionClauseList Extract False_ FrameClause FromClause FromGrouping
    Function FunctionElement FunctionFilter GenerativeSelect Grouping HasCTE
    Insert Join Label LambdaElement Lateral Null OrderByList Over
    ReleaseSavepointClause ReturnsRows RollbackToSavepointClause SavepointClause
    ScalarSelect ScalarValues Select SelectBase Selectable StatementLambdaElement
    Subquery TString TableClause TableSample TableValuedAlias TableValuedColumn
    TextAsFrom TextClause TextualSelect True_ TryCast Tuple TypeClause TypeCoerce
    UnaryExpression Update UpdateBase Values ValuesBase WithinGroup
    aggregate_order_by alias all_ and_ any_ asc between bindparam bitwise_not case
    cast collate column cte delete desc distinct except_ except_all exists extract
    false from_dml_column funcfilter insert intersect intersect_all join label
    lambda_stmt lateral literal literal_column not_ null nulls_first nulls_last
    nullsfirst nullslast or_ outerjoin outparam over select table tablesample text true
    try_cast tstring tuple_ type_coerce union union_all update values within_group
    CacheKey ColumnCollection ColumnExpressionArgument ColumnOperators Executable
    ExecutableStatement FrameClauseType HasPrefixes HasSuffixes LABEL_STYLE_DEFAULT
    LABEL_STYLE_DISAMBIGUATE_ONLY LABEL_STYLE_NONE LABEL_STYLE_TABLENAME_PLUS_COL
    OperatorClass Operators SQLColumnExpression SelectLabelStyle Visitable
    WriteableColumnCollection annotations custom_op func modifier quoted_name
    """.split()
)

# Includes the raw modifiers guarded above, normal expression composition,
# and programmatic extension and compiler hooks that require trusted Python code.
REVIEWED_METHODS = frozenset(
    """
    add_columns add_cte aggregate_order_by alias all_ any_ apply_syntax_extension_point
    argument_for as_comparison as_scalar asc between bitwise_and bitwise_lshift
    bitwise_not bitwise_or bitwise_rshift bitwise_xor bool_op cast collate column
    column_valued compare compile concat contains correlate correlate_except
    corresponding_column cte desc distinct endswith except_ except_all execution_options
    exists ext fetch filter filter_by from_select from_statement get_children
    get_dialect_option get_execution_options get_final_froms get_label_style group_by
    having icontains iendswith ilike in_ inline intersect intersect_all into is_
    is_derived_from is_distinct_from is_not is_not_distinct_from isnot
    isnot_distinct_from istartswith join join_from label lateral like limit match
    memoized_attribute memoized_instancemethod not_ilike not_in not_like notilike
    notin_ notlike nulls_first nulls_last nullsfirst nullslast offset op operate
    options order_by ordered_values outerjoin outerjoin_from over params prefix_with
    reduce_columns regexp_match regexp_replace replace_selectable return_defaults
    returning reverse_operate scalar_subquery scalar_table_valued select select_from
    self_group set_label_style shares_lineage slice startswith subquery suffix_with
    table_valued tablesample union union_all unique_params using values where
    with_cols with_dialect_options with_for_update with_hint with_only_columns
    with_statement_hint within_group within_group_type
    """.split()
)


def test_sqlalchemy_exposes_only_reviewed_expression_apis() -> None:
    factories = {name for name in vars(expression) if not name.startswith("_")}
    methods = {
        name
        for cls in (
            expression.ClauseElement,
            expression.ColumnElement,
            expression.FromClause,
            expression.Select,
            expression.CompoundSelect,
            expression.Insert,
            expression.Update,
            expression.Delete,
            expression.FunctionElement,
        )
        for name in dir(cls)
        if not name.startswith("_") and callable(getattr(cls, name))
    }
    assert not factories - REVIEWED_FACTORIES, sorted(factories - REVIEWED_FACTORIES)
    assert not methods - REVIEWED_METHODS, sorted(methods - REVIEWED_METHODS)
