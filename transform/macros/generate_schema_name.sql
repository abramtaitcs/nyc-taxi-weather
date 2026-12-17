{#
    dbt's default would name the schemas main_silver and main_gold (target schema + custom schema).
    This override uses the custom schema as-is, so the layers are simply bronze, silver and gold.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name else target.schema }}
{%- endmacro %}
