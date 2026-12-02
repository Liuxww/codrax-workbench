import unittest

from perfsage.workbench.frame_lock_answer import render_frame_lock_answer


class FrameLockAnswerTest(unittest.TestCase):
    frame = dict(vsync_id=42, thread_id=101, start_ns=0, end_ns=40_000_000)
    callback = dict(name='Choreographer#doFrame 42', thread_id=101, start_ns=50, end_ns=30_000_000)
    named = dict(marker='monitor contention with owner Worker (44)', start_ns=1000, end_ns=61000,
                 waiter_tid=101, owner_name='Worker', owner_tid_raw=44, owner_host_tid=None,
                 blocked_ns=13000, begin_line=7, end_line=13, wait_site='Store.read', holder_site='Store.list')

    def test_reports_the_measured_wait_and_keeps_another_owner_separate(self):
        longer = dict(self.named, marker='Lock contention on InternTable lock', start_ns=100000,
                      end_ns=762000, blocked_ns=627000, owner_name=None, owner_tid_raw=55)
        answer = render_frame_lock_answer(self.frame, dict(status='ready', callback=self.callback, waits=[longer, self.named]))
        wait, owner, impact = answer.split('2. **')[0], answer.split('2. **')[1].split('3. **')[0], answer.split('3. **')[1]
        self.assertIn('0.06 ms', wait)
        self.assertIn('裁片第 7 至 13 行', wait)
        self.assertIn('`Worker`', owner)
        self.assertIn('自报线程号 44', owner)
        self.assertIn('宿主 TID 的映射证据不足', owner)
        self.assertNotIn('55', owner)
        self.assertIn('InternTable', impact)
        self.assertIn('0.627 ms', impact)
        self.assertIn('截止时间仍证据不足', impact)

    def test_unmapped_owner_and_absent_schedule_do_not_imply_a_host_or_a_frame_delay(self):
        wait = dict(self.named, marker='Lock contention on InternTable lock (owner tid: 0)',
                    owner_name=None, owner_tid_raw='0', blocked_ns=None)
        answer = render_frame_lock_answer(self.frame, dict(status='ready', callback=self.callback, waits=[wait]))
        self.assertIn('是否等锁 · 证据支持', answer)
        self.assertIn('谁持锁 · 证据不足', answer)
        self.assertIn('是否拖慢本帧 · 证据不足', answer)

        wait.update(owner_host_tid=302, blocked_ns=0)
        answer = render_frame_lock_answer(self.frame, dict(status='ready', callback=self.callback, waits=[wait]))
        self.assertIn('已映射的宿主 TID 302', answer)
        self.assertIn('相交 0 ms', answer)

    def test_missing_callback_and_uninstrumented_lock_are_each_inconclusive(self):
        for result in (dict(status='insufficient', reason='无可核验的回调'),
                       dict(status='ready', callback=self.callback, waits=[])):
            with self.subTest(result=result):
                answer = render_frame_lock_answer(self.frame, result)
                self.assertEqual(answer.count('· 证据不足'), 3)
                self.assertNotIn('证据反驳', answer)


if __name__ == '__main__':
    unittest.main()
