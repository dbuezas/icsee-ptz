import { createSignal } from "solid-js";
import { sofia } from "./md5";
import { setAuth, loginError, setLoginError } from "./state";
import { Pw } from "./ui";

export default function Login() {
  const [user, setUser] = createSignal("admin");
  const [pw, setPw] = createSignal("");
  const [remember, setRemember] = createSignal(false);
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
          <Pw value={pw()} onInput={setPw} autocomplete="current-password" />
          <span class="dim hint">The camera's own login, the same as in the iCSee app.</span>
        </label>
        <label class="row"><input type="checkbox" checked={remember()} onChange={(e) => setRemember(e.currentTarget.checked)} />Remember me on this browser</label>
        <button>Sign in</button>
        <p class="err">{loginError()}</p>
      </form>
    </div>
  );
}
