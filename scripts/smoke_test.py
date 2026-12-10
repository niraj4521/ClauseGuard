from pydantic import BaseModel, Field
from app.llm import get_llm


class ClauseRisk(BaseModel):
    clause_type: str = Field(description="e.g. termination, liability, payment")
    risk: str = Field(description="one of: low, medium, high")
    reason: str


def main() -> None:
    llm = get_llm()

    print("1) Plain call:")
    print(llm.invoke("Reply with exactly one word: ready").content)

    print("\n2) Structured output:")
    structured = llm.with_structured_output(ClauseRisk)
    result = structured.invoke(
        "Assess this clause: 'Either party may terminate this agreement "
        "at any time without notice or cause.'"
    )
    print(result)


if __name__ == "__main__":
    main()