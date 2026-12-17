{#
    A deterministic key from a list of columns: md5 of their text values joined with '|'.
    NULLs become a visible token so (a, NULL, b) and (a, b, NULL) cannot collide.
    Same idea as dbt_utils.generate_surrogate_key, inlined so a clean checkout needs no package download.
#}
{% macro surrogate_key(columns) -%}
    md5(concat_ws('|'
        {%- for column in columns %}, coalesce(cast({{ column }} as varchar), '_null_'){% endfor %}
    ))
{%- endmacro %}
