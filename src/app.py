import argparse
import os

from dotenv import load_dotenv

from src.database import init_db
from src.excel_reporter import build_excel_report
from src.insights import generate_insights
from src.nl_to_sql import generate_and_run_sql


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="NL-to-SQL & Automated Excel Insights")
    parser.add_argument("--seed", action="store_true", help="Initialize and seed the SQLite database")
    parser.add_argument("--ask", type=str, help="Natural language question to run")
    parser.add_argument("--max-rows", type=int, default=500, help="Maximum rows returned")
    args = parser.parse_args()

    if args.seed:
        db_path = init_db(seed=True)
        print(f"Database ready at: {db_path}")

    if args.ask:
        sql, explanation, df, retries = generate_and_run_sql(args.ask, max_rows=args.max_rows)
        insights = generate_insights(args.ask, sql, df)
        out_dir = os.getenv("OUTPUT_DIR", "outputs")
        report_path = build_excel_report(args.ask, sql, explanation, df, insights, out_dir=out_dir)

        print(f"Retries: {retries}")
        print(f"SQL: {sql}")
        print(f"Rows: {len(df)}")
        print(f"Summary: {insights.executive_summary}")
        print(f"Report: {report_path}")

    if not args.seed and not args.ask:
        parser.print_help()


if __name__ == "__main__":
    main()
