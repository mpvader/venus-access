#!/usr/bin/env python3
# Tests remote support and its end time, Settings/System/RemoteSupportUntil,
# with the real localsettings on a private D-Bus. Run by run-in-container.sh.
#
# venus-access runs under libfaketime at SPEED times real time, so its
# minute check comes every few seconds instead of waiting for it.

import glob
import os
import subprocess
import tempfile
import time
import unittest

import dbus

SPEED = 10
TICK = 2 * 60 / SPEED  # real seconds in which venus-access surely checks again
DAY = 24 * 3600

LIBFAKETIME = glob.glob('/usr/lib/*/faketime/libfaketime.so.1')[0]
SETTINGS = 'com.victronenergy.settings'
KEYS = '/run/ssh_support_keys'


def wait_for(condition, timeout=3):
	end = time.time() + timeout
	while not condition():
		if time.time() > end:
			return False
		time.sleep(0.05)
	return True


class RemoteSupportTest(unittest.TestCase):
	def setUp(self):
		self.bus = dbus.SessionBus()
		self.dir = tempfile.TemporaryDirectory()
		self.localsettings = subprocess.Popen(
			['python3', os.environ['LOCALSETTINGS'] + '/localsettings.py',
				'--path', self.dir.name, '--no-delay'],
			stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
		self.assertTrue(wait_for(lambda: self.bus.name_has_owner(SETTINGS)))
		self.start()

	def tearDown(self):
		self.stop()
		self.localsettings.terminate()
		self.localsettings.wait()
		self.dir.cleanup()
		subprocess.run('rm -rf /service/* ' + KEYS, shell=True)

	def start(self):
		self.started = time.time()
		env = dict(os.environ, LD_PRELOAD=LIBFAKETIME, FAKETIME='+0 x%d' % SPEED)
		self.venus_access = subprocess.Popen(
			[os.environ['VENUS_ACCESS']], env=env,
			stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
		self.assertTrue(wait_for(lambda: self.has_setting('RemoteSupportUntil')))

	def stop(self):
		self.venus_access.terminate()
		self.venus_access.wait()

	def fake_now(self):
		return self.started + SPEED * (time.time() - self.started)

	def setting(self, name):
		return self.bus.get_object(SETTINGS, '/Settings/System/' + name)

	def has_setting(self, name):
		try:
			self.get(name)
			return True
		except dbus.DBusException:
			return False

	def get(self, name):
		return int(self.setting(name).GetValue())

	def set(self, name, value):
		self.assertEqual(self.setting(name).SetValue(dbus.Int64(value)), 0)

	def expect(self, name, value, timeout=3):
		wait_for(lambda: self.get(name) == value, timeout)
		self.assertEqual(self.get(name), value)

	def assert_on(self):
		self.assertEqual(self.get('RemoteSupport'), 1)
		self.assertTrue(wait_for(lambda: os.path.islink(KEYS) and
			os.path.isdir('/service/ssh-tunnel') and os.path.isdir('/service/openssh')))

	def assert_until_in_30_days(self):
		self.assertTrue(wait_for(lambda: self.get('RemoteSupportUntil') != 0))
		self.assertAlmostEqual(self.get('RemoteSupportUntil'), self.fake_now() + 30 * DAY, delta=60)

	def test_enable_without_end_time_gets_30_days(self):
		self.set('RemoteSupport', 1)
		self.assert_until_in_30_days()
		self.assert_on()

	def test_disable_clears_end_time_and_stops_tunnel(self):
		self.set('RemoteSupport', 1)
		self.assert_until_in_30_days()
		self.assert_on()
		self.set('RemoteSupport', 0)
		self.expect('RemoteSupportUntil', 0)
		self.assertTrue(wait_for(lambda: not os.path.lexists(KEYS) and
			not os.path.exists('/service/ssh-tunnel') and not os.path.exists('/service/openssh')))

	def test_end_time_set_first_turns_off_by_itself(self):
		# the order a writer must use: end time first, then enable
		until = int(self.fake_now()) + 3 * SPEED
		self.set('RemoteSupportUntil', until)
		self.set('RemoteSupport', 1)
		self.assert_on()
		self.assertEqual(self.get('RemoteSupportUntil'), until)
		self.expect('RemoteSupport', 0, 3 + TICK)
		self.expect('RemoteSupportUntil', 0)

	def test_always_on_stays_on(self):
		self.set('RemoteSupportUntil', -1)
		self.set('RemoteSupport', 1)
		time.sleep(TICK)
		self.assert_on()
		self.assertEqual(self.get('RemoteSupportUntil'), -1)

	def test_end_time_in_the_past_turns_off_at_once(self):
		self.set('RemoteSupport', 1)
		self.assert_until_in_30_days()
		self.set('RemoteSupportUntil', 1)
		self.expect('RemoteSupport', 0)

	def test_expire_while_stopped_turns_off_at_start(self):
		self.set('RemoteSupport', 1)
		self.assert_until_in_30_days()
		self.stop()
		self.set('RemoteSupportUntil', 1)
		self.start()
		self.expect('RemoteSupport', 0)

	def test_enable_while_stopped_gets_30_days_at_start(self):
		self.stop()
		self.set('RemoteSupport', 1)
		self.start()
		self.assert_until_in_30_days()

	def test_end_time_after_2038_stays_on(self):
		# venus-access must see the new end time, or it turns off at the first one
		self.set('RemoteSupportUntil', int(self.fake_now()) + 3 * SPEED)
		self.set('RemoteSupport', 1)
		self.set('RemoteSupportUntil', 2**33)
		time.sleep(3 + TICK)
		self.assert_on()
		self.assertEqual(self.get('RemoteSupportUntil'), 2**33)


if __name__ == '__main__':
	unittest.main(verbosity=2)
