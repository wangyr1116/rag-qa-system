# Pydantic 2.7 · Per-item validation

In `@field_validator`, `each_item` is unavailable. Attach validation metadata to the element type using `Annotated`, such as `list[Annotated[int, Field(ge=0)]]`.

Source: https://pydantic.dev/docs/validation/2.7/get-started/migration/#changes-to-validators
