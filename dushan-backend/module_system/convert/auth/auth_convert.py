from collections import defaultdict
from datetime import timezone

from module_system.controller.admin.auth.vo.auth.auth_login_resp_vo import AuthLoginRespVO
from module_system.controller.admin.auth.vo.auth.auth_permission_info_resp_vo import (
    AuthPermissionInfoRespVO,
)
from module_system.controller.admin.auth.vo.auth.menu_vo import MenuVO
from module_system.controller.admin.auth.vo.auth.user_vo import UserVO
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO


class AuthConvert:
    """系统认证转换器"""

    @staticmethod
    def convert_oauth_to_auth_login_resp(access_token) -> AuthLoginRespVO:
        """将 OAuth2AccessTokenDO 转换为 AuthLoginRespVO"""
        expires_time_millis = int(
            access_token.expires_time.replace(tzinfo=timezone.utc).timestamp() * 1000
        )
        return AuthLoginRespVO(
            user_id=access_token.user_id,
            access_token=access_token.access_token,
            refresh_token=access_token.refresh_token,
            expires_time=expires_time_millis,
            refresh_expires_time=int(
                access_token.refresh_expires_time.replace(tzinfo=timezone.utc).timestamp() * 1000
            ),
        )

    @staticmethod
    def convert_permission_info(
        user: AdminUserDO, roles: list[RoleDO], menus: list[MenuDO]
    ) -> AuthPermissionInfoRespVO:
        """将用户、角色、菜单信息组装为权限信息响应"""
        return AuthPermissionInfoRespVO(
            user=UserVO(
                id=user.id,
                username=user.username,
                nickname=user.nickname or "",
                avatar=user.avatar or "",
                dept_id=user.dept_id,
            ),
            roles=[role.code for role in roles],
            permissions=[menu.permission for menu in menus if menu.permission],
            menus=AuthConvert._build_menu_tree(menus),
        )

    @staticmethod
    def _convert_tree_node(menu: MenuDO) -> MenuVO:
        """MenuDO → MenuVO，非空列缺失直接报错，保留合法空串"""
        if menu.path is None:
            raise ValueError(f"菜单缺少路径字段: id={menu.id}")
        if menu.icon is None:
            raise ValueError(f"菜单缺少图标字段: id={menu.id}")
        return MenuVO(
            id=menu.id,
            parent_id=menu.parent_id,
            name=menu.name,
            path=menu.path,
            component=menu.component or "",
            component_name=menu.component_name or "",
            icon=menu.icon,
            visible=menu.visible,
            keep_alive=menu.keep_alive,
            always_show=menu.always_show,
            children=None,
            kind=menu.kind,
            url=menu.url,
            data_permission=menu.data_permission,
        )

    @staticmethod
    def _build_menu_tree(menu_list: list[MenuDO]) -> list[MenuVO]:
        """构建菜单树；存在重复节点编号或层级循环时直接报错。"""
        if not menu_list:
            return []
        filtered_menus = [m for m in menu_list if m.kind in {"group", "page", "link", "iframe"}]
        if not filtered_menus:
            return []
        node_list: list[MenuVO] = [
            AuthConvert._convert_tree_node(m)
            for m in sorted(filtered_menus, key=lambda m: (m.sort, m.id))
        ]
        parent_by_id: dict[str, str] = {}
        children_map: dict[str, list[MenuVO]] = defaultdict(list)
        for node in node_list:
            if node.id in parent_by_id:
                raise ValueError(f"菜单层级存在循环或重复节点: id={node.id}")
            parent_by_id[node.id] = node.parent_id
            children_map[node.parent_id].append(node)

        state: dict[str, int] = {}
        for node_id in parent_by_id:
            if state.get(node_id) == 2:
                continue
            trail: list[str] = []
            current: str | None = node_id
            while current is not None and current in parent_by_id:
                mark = state.get(current)
                if mark == 1:
                    raise ValueError(f"菜单层级存在循环: id={current}")
                if mark == 2:
                    break
                state[current] = 1
                trail.append(current)
                current = parent_by_id[current]
            for visited_id in trail:
                state[visited_id] = 2

        def build_tree(pid: str) -> list[MenuVO]:
            tree: list[MenuVO] = []
            children_nodes = children_map.get(pid, [])
            for tree_node in children_nodes:
                child_tree: list[MenuVO] = build_tree(tree_node.id)
                if tree_node.kind == "group" and not child_tree:
                    continue
                if child_tree:
                    tree_node.children = child_tree
                tree.append(tree_node)
            return tree

        return build_tree(str(MenuDO.ID_ROOT))
