from discord import Bot, Member, Role
from fastapi import HTTPException

from typing import Literal

from src.database.models.dynamic_role import RoleCategory
from src.webhooks.handlers.base import BaseHandler
from src.webhooks.types import WebhookBody, WebhookEvent


class MPHandler(BaseHandler):
    async def handle(self, body: WebhookBody, bot: Bot):
        """
        Handles incoming webhook events and performs actions accordingly.

        This function processes different webhook events originating from the
        HTB Account.
        """
        if body.event == WebhookEvent.HOF_CHANGE:
            return await self._handle_hof_change(body, bot)
        elif body.event == WebhookEvent.RANK_UP:
            return await self._handle_rank_up(body, bot)
        elif body.event == WebhookEvent.SUBSCRIPTION_CHANGE:
            return await self._handle_subscription_change(body, bot)
        elif body.event == WebhookEvent.SEASON_RANK_CHANGE:
            return await self._handle_season_rank(body, bot)
        else:
            raise ValueError(f"Invalid event: {body.event}")

    async def _handle_subscription_change(self, body: WebhookBody, bot: Bot) -> dict:
        """
        Handles the subscription change event.
        """
        discord_id, _ = self.validate_common_properties(body)
        subscription_name = self.validate_property(
            body.properties.get("subscription_name"), "subscription_name"
        )

        member = await self.get_guild_member(discord_id, bot)

        subscription_id = bot.role_manager.get_post_or_rank(subscription_name)
        if not subscription_id:
            raise ValueError(f"Invalid subscription name: {subscription_name}")

        role_group = bot.role_manager.get_group_ids("subscription_labs")
        await self.swap_role_in_group(member, subscription_id, role_group, bot)

        return self.success()

    async def _handle_hof_change(self, body: WebhookBody, bot: Bot) -> dict:
        """
        Handles the HOF change event.
        """
        self.logger.info("Handling HOF change event.")
        discord_id, account_id = self.validate_common_properties(body)
        hof_tier: Literal["1", "10"] = self.validate_property(
            self.get_property_or_trait(body, "hof_tier"),
            "hof_tier",  # type: ignore
        )

        rank_one_id = bot.role_manager.get_role_id("position", "1")
        rank_ten_id = bot.role_manager.get_role_id("position", "10")
        hof_roles = {
            "1": bot.guilds[0].get_role(rank_one_id) if rank_one_id else None,
            "10": bot.guilds[0].get_role(rank_ten_id) if rank_ten_id else None,
        }

        member = await self.get_guild_member(discord_id, bot)
        member_roles = member.roles

        if not member:
            msg = f"Cannot find member {discord_id}"
            self.logger.warning(
                msg, extra={"account_id": account_id, "discord_id": discord_id}
            )
            raise ValueError(msg)

        async def _swap_hof_roles(member: Member, role_to_grant: Role | None):
            """Grants a HOF role to a member and removes the other HOF role"""
            if not role_to_grant:
                return

            member_hof_role = next(
                (r for r in member_roles if r in hof_roles.values()), None
            )
            if member_hof_role:
                await member.remove_roles(member_hof_role, atomic=True)
            await member.add_roles(role_to_grant, atomic=True)

        if int(hof_tier) == 1:
            # Find existing top 1 user and make them a top 10
            if existing_top_one_user := await self._find_user_with_role(
                bot, hof_roles["1"]
            ):
                if existing_top_one_user.id != member.id:
                    await _swap_hof_roles(existing_top_one_user, hof_roles["10"])
                else:
                    return self.success()

            # Grant top 1 role to member
            await _swap_hof_roles(member, hof_roles["1"])
            return self.success()

        # Just grant top 10 role to member
        elif int(hof_tier) == 10:
            await _swap_hof_roles(member, hof_roles["10"])
            return self.success()

        else:
            err = ValueError(f"Invalid HOF tier: {hof_tier}")
            self.logger.error(
                err,
                extra={
                    "account_id": account_id,
                    "discord_id": discord_id,
                    "hof_tier": hof_tier,
                },
            )
            raise err

    async def _handle_rank_up(self, body: WebhookBody, bot: Bot) -> dict:
        """
        Handles the rank up event.
        """
        discord_id, account_id = self.validate_common_properties(body)
        rank = self.validate_property(self.get_property_or_trait(body, "rank"), "rank")

        name = str(rank).strip()
        ranks = RoleCategory.RANK.value
        # Only rank roles: the swap below is limited to the rank group, so a role from
        # any other category (e.g. a position "1"/"10") could never be granted here.
        rank_id = bot.role_manager.get_role_id(ranks, name)
        if not rank_id:
            # 4xx, not 500: the sender must not retry an event that can never succeed
            # (e.g. "Deleted", "Moderator" or "Admin", which carry no rank role).
            self.logger.warning(
                "No role configured for rank '%s'",
                name,
                extra={"account_id": account_id, "discord_id": discord_id},
            )
            raise HTTPException(status_code=422, detail=f"Unknown rank: {name}")

        member = await self.get_guild_member(discord_id, bot)

        role_group = bot.role_manager.get_group_ids(ranks)
        changes_made = await self.swap_role_in_group(member, rank_id, role_group, bot)

        if not changes_made:
            return self.success()  # No changes needed

        return self.success()

    async def _handle_season_rank(self, body: WebhookBody, bot: Bot) -> dict:
        """
        Handles the season rank event.
        """
        discord_id, account_id = self.validate_common_properties(body)
        season_rank = self.validate_property(
            self.get_property_or_trait(body, "season_rank"), "season_rank"
        )

        season_role_id = bot.role_manager.get_season_role_id(season_rank)
        if not season_role_id:
            err = ValueError(f"Cannot find role for '{season_rank}'")
            self.logger.error(
                err,
                extra={
                    "account_id": account_id,
                    "discord_id": discord_id,
                    "season_rank": season_rank,
                },
            )
            raise err

        member = await self.get_guild_member(discord_id, bot)

        role_group = bot.role_manager.get_group_ids("season")
        await self.swap_role_in_group(member, season_role_id, role_group, bot)

        return self.success()