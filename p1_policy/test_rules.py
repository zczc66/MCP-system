"""运行 python -m unittest -v p1_policy.test_rules。测试真实权限函数和网关。"""
import unittest
from unittest.mock import Mock, call

from kit.contract import Auth, Denied, PROJECT, QUERY, Reply, Request, WRITE
from kit.gateway import handle
from p1_policy.rules import allowed


class PermissionTests(unittest.TestCase):
    def test_matrix(self):
        # 表中直接使用协议约定的字符串，避免测试跟着配置错误一起改变。
        cases = [
            # 身份，项目，允许查询，允许写入
            ("alice", "P001", True, False),
            ("alice", "P002", False, False),
            ("bob", "P001", True, True),
            ("bob", "P002", False, False),
            ("unknown", "P001", False, False),
            ("unknown", "P002", False, False),
        ]
        for user, project, read, write in cases:
            for tool, expected in (("query_data", read), ("write_report", write)):
                with self.subTest(user=user, project=project, tool=tool):
                    self.assertIs(allowed(user, tool, project), expected)

    def test_no_wildcards_normalization_or_unknown_actions(self):
        for grant in [
            ("Bob", WRITE, PROJECT), ("bob ", QUERY, PROJECT), ("", QUERY, PROJECT),
            ("admin", QUERY, PROJECT), ("bob", "delete_report", PROJECT),
            ("bob", "*", PROJECT), ("bob", "QUERY_DATA", PROJECT),
            ("bob", WRITE, "p001"), ("bob", QUERY, "P001 "), ("bob", QUERY, "*"),
        ]:
            with self.subTest(grant=grant):
                self.assertIs(allowed(*grant), False)

    def test_invalid_types_are_denied_without_coercion(self):
        for value in (None, True, 1, b"bob", [], {}):
            for index in range(3):
                grant = ["bob", WRITE, PROJECT]
                grant[index] = value
                with self.subTest(grant=grant):
                    self.assertIs(allowed(*grant), False)


class GatewayTests(unittest.TestCase):
    """用调用记录观察短路位置。认证、去重及存储由测试替身承担。"""

    def setUp(self):
        self.req = Request(
            WRITE, {"project_id": PROJECT, "content": "项目合计 120"},
            Auth(1, "bob", 1800000000, "a" * 32, "b" * 64),
        )
        self.steps = Mock()
        self.steps.guard.verify.return_value = "bob"
        self.steps.allowed.side_effect = allowed
        self.steps.guard.claim.return_value = None
        self.steps.tools.execute.return_value = {"report_id": 1}

    def dispatch(self, arguments, tool=WRITE):
        return handle(tool, arguments, guard=self.steps.guard,
                      allowed=self.steps.allowed, tools=self.steps.tools)

    def test_success_order_and_verified_author(self):
        reply = self.dispatch(self.req.arguments())
        self.assertEqual(reply, Reply("OK", {"report_id": 1}))
        self.assertEqual(self.steps.mock_calls, [
            call.guard.verify(self.req),
            call.allowed("bob", WRITE, PROJECT),
            call.guard.claim("bob", self.req),
            call.tools.execute("bob", WRITE, self.req.payload),
        ])

    def test_uses_verified_identity_instead_of_kid(self):
        # 测试替身刻意让密钥标识和已验证身份不同。
        self.steps.guard.verify.return_value = "alice"
        self.assertEqual(self.dispatch(self.req.arguments()), Reply("FORBIDDEN"))
        self.assertEqual(self.steps.mock_calls, [
            call.guard.verify(self.req), call.allowed("alice", WRITE, PROJECT),
        ])

    def test_cross_project_never_claims_or_executes(self):
        for tool in (QUERY, WRITE):
            args = self.req.arguments()
            args["payload"]["project_id"] = "P002"
            if tool == QUERY:
                del args["payload"]["content"]
            with self.subTest(tool=tool):
                self.assertEqual(self.dispatch(args, tool), Reply("FORBIDDEN"))
        self.steps.guard.claim.assert_not_called()
        self.steps.tools.execute.assert_not_called()

    def test_rejects_blank_oversized_or_malformed_content_before_auth(self):
        for content in ("", " \r\n\t\u3000", "字" * 1001, "\ud800", None, [], 0):
            with self.subTest(content=repr(content)[:12]):
                args = self.req.arguments()
                args["payload"]["content"] = content
                self.assertEqual(self.dispatch(args), Reply("BAD_REQUEST"))
        self.assertEqual(self.steps.mock_calls, [])

    def test_preserves_valid_text_at_both_length_limits(self):
        for content in ("字", "  报告\n" + "文" * 995):
            with self.subTest(length=len(content)):
                args = self.req.arguments()
                args["payload"]["content"] = content
                self.assertEqual(self.dispatch(args).code, "OK")
                self.steps.tools.execute.assert_called_with("bob", WRITE, args["payload"])

    def test_rejects_missing_or_extra_fields_before_auth(self):
        args = self.req.arguments()
        payload, auth = args["payload"], args["auth"]
        for invalid in (
            None, [], {}, {"payload": payload}, {"auth": auth},
            {**args, "role": "admin"}, {**args, "tool": QUERY},
            {**args, "payload": {"project_id": PROJECT}},
            {**args, "payload": {**payload, "user": "bob"}},
            {**args, "payload": {**payload, "project_id": "P01"}},
            {**args, "auth": {**auth, "role": "editor"}},
            {**args, "auth": {key: value for key, value in auth.items() if key != "tag"}},
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.dispatch(invalid), Reply("BAD_REQUEST"))
        self.assertEqual(self.dispatch(args, QUERY), Reply("BAD_REQUEST"))
        self.assertEqual(self.dispatch(args, "unknown_tool"), Reply("BAD_REQUEST"))
        self.assertEqual(self.steps.mock_calls, [])

    def test_invalid_auth_shape_never_reaches_verifier(self):
        for key, value in (
            ("v", True), ("v", 2), ("ts", False), ("ts", 0), ("ts", 2**63),
            ("ts", "1800000000"), ("kid", ""), ("kid", "b" * 33), ("nonce", "Z" * 32),
            ("nonce", "a" * 31), ("tag", "b" * 63), ("tag", None),
        ):
            with self.subTest(key=key, value=value):
                args = self.req.arguments()
                args["auth"][key] = value
                self.assertEqual(self.dispatch(args), Reply("BAD_REQUEST"))
        self.assertEqual(self.steps.mock_calls, [])

    def test_auth_or_time_failure_stops_before_policy(self):
        for code in ("AUTH_FAILED", "EXPIRED"):
            with self.subTest(code=code):
                self.steps.reset_mock()
                self.steps.guard.verify.side_effect = Denied(code)
                self.assertEqual(self.dispatch(self.req.arguments()), Reply(code))
                self.assertEqual(self.steps.mock_calls, [call.guard.verify(self.req)])

    def test_policy_requires_explicit_true(self):
        self.steps.allowed.side_effect = None
        for result in (False, None, "False", 1):
            with self.subTest(result=result):
                self.steps.allowed.return_value = result
                self.assertEqual(self.dispatch(self.req.arguments()), Reply("FORBIDDEN"))
        self.steps.guard.claim.assert_not_called()
        self.steps.tools.execute.assert_not_called()

    def test_replay_stops_before_execution(self):
        self.steps.guard.claim.side_effect = Denied("REPLAY")
        self.assertEqual(self.dispatch(self.req.arguments()), Reply("REPLAY"))
        self.steps.guard.claim.assert_called_once_with("bob", self.req)
        self.steps.tools.execute.assert_not_called()

    def test_storage_failure_is_not_a_success_or_a_replay(self):
        self.steps.guard.claim.side_effect = OSError("test storage unavailable")
        with self.assertRaises(OSError):
            self.dispatch(self.req.arguments())
        self.steps.tools.execute.assert_not_called()

    def test_unexpected_claim_return_stops_execution(self):
        self.steps.guard.claim.return_value = False
        with self.assertRaises(TypeError):
            self.dispatch(self.req.arguments())
        self.steps.tools.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
