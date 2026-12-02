"""
FleetGuard — Rule Executor
Executes validation rules with support for future telemetry, timeouts, and parallelization.
"""

import asyncio
import logging
from typing import List

from infrastructure.validation.rule import BaseValidationRule
from schemas.validation_sdk import ValidationContext, RuleResult, RuleSeverity, RuleCategory, RuleStatus

logger = logging.getLogger("fleetguard.infrastructure.validation.executor")


class RuleExecutor:
    """
    Responsible for safely executing a single rule or a batch of rules.
    Provides isolation, error handling, and future tracing/metrics hooks.
    """
    
    async def execute_rule(self, rule: BaseValidationRule, context: ValidationContext) -> RuleResult:
        """
        Executes a single validation rule safely.
        If the rule raises an unhandled exception, it is caught here and converted
        into a RuleResult with WARNING severity and ERROR status (flagging DISPUTED),
        failing closed cleanly without crashing the engine.
        """
        logger.debug(f"Executing rule '{rule.name}' (Category: {rule.category}, Priority: {rule.priority})")
        try:
            return await rule.evaluate(context)
        except Exception as e:
            logger.exception(f"Rule '{rule.name}' failed with an unhandled exception: {e}")
            return RuleResult(
                rule_name=rule.name,
                status=RuleStatus.ERROR,
                severity=RuleSeverity.WARNING,
                message=f"Rule crashed during execution: {type(e).__name__}",
                recommendation="Investigate rule implementation and input data."
            )

    async def execute_all(self, rules: List[BaseValidationRule], context: ValidationContext) -> List[RuleResult]:
        """Executes all applicable rules sequentially based on priority, failing closed on applicability errors."""
        results = []
        for rule in rules:
            try:
                if rule.applies_to(context):
                    result = await self.execute_rule(rule, context)
                    results.append(result)
            except Exception as e:
                logger.error(f"Failed to evaluate applicability for rule '{rule.name}': {e}")
                results.append(
                    RuleResult(
                        rule_name=rule.name,
                        status=RuleStatus.ERROR,
                        severity=RuleSeverity.WARNING,
                        message=f"Rule applicability check failed: {type(e).__name__}",
                        recommendation="Investigate validation context and rule filter."
                    )
                )
                
        return results
