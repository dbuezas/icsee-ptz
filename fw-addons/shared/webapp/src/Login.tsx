import { createSignal } from "solid-js";
import { sofia } from "./md5";
import { setAuth, loginError, setLoginError } from "./state";
import { Icon } from "./ui";

const EYE = "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 100 6 3 3 0 000-6z";
const EYE_OFF = "M3 3l18 18M10.6 5.1A10 10 0 0112 5c6.5 0 10 7 10 7a17 17 0 01-3.2 4.2M6.6 6.6C3.7 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 005.4-1.6M9.9 9.9a3 3 0 004.2 4.2";

export default function Login() {
  const [user, setUser] = createSignal("admin");
  const [pw, setPw] = createSignal("");
  const [remember, setRemember] = createSignal(false);
  const [show, setShow] = createSignal(false);
  const submit = (e: SubmitEvent) => {
    e.preventDefault();
    setLoginError("");
    setAuth({ u: user(), h: sofia(pw()) }, remember()); // the connection effect logs in, or puts the error here
    setPw("");
  };
  return (
    <div class="login">
      <form class="card" onSubmit={submit}>
        <h1>Camera</h1>
        <label>User<input value={user()} onInput={(e) => setUser(e.currentTarget.value)} autocomplete="username" required /></label>
        <label>
          Password
          <span class="pw">
            <input type={show() ? "text" : "password"} value={pw()} onInput={(e) => setPw(e.currentTarget.value)} autocomplete="current-password" />
            <button type="button" class="i" title={show() ? "Hide password" : "Show password"} aria-pressed={show()} onClick={() => setShow(!show())}>
              <Icon d={show() ? EYE_OFF : EYE} stroke />
            </button>
          </span>
          <span class="dim hint">The camera's own login, the same as in the iCSee app.</span>
        </label>
        <label class="row"><input type="checkbox" checked={remember()} onChange={(e) => setRemember(e.currentTarget.checked)} />Remember me on this browser</label>
        <button>Sign in</button>
        <p class="err">{loginError()}</p>
      </form>
    </div>
  );
}
