(function () {

    const area = document.querySelector(
        ".member-area"
    );

    const count = document.querySelector(
        "#memberCount"
    );

    const sideFoot = document.querySelector(
        ".side-foot"
    );

    const chatMessages = document.querySelector(
        "#messages"
    );

    const sendButton = document.querySelector(
        "#sendBtn"
    );

    const messageInput = document.querySelector(
        "#messageInput"
    );

    const status = document.createElement("div");

    status.className = "connection-status";

    status.textContent = "正在連線...";

    sideFoot.replaceChildren(status);

    let wasConnected = false;

    function createHeading(text) {

        const heading = document.createElement(
            "div"
        );

        heading.className = "member-heading";

        heading.textContent = text;

        return heading;
    }


    function createMember(member) {

        const row = document.createElement("div");

        row.className = "member dynamic-member";

        if (!member.online) {
            row.classList.add("offline-member");
        }

        const self = member.id === window.starChatUserId;

        if (self) {
            row.classList.add("current");
        }

        const avatar = document.createElement("span");

        avatar.className = "avatar";

        avatar.textContent = Array.from(
            member.nickname
        )[0] || "U";

        const name = document.createElement("span");

        name.className = "member-name";

        name.textContent = member.nickname;

        name.title = member.nickname + (member.status ? " | " + member.status : "");
        if(member.role === "admin") name.textContent += " [管理員]";
        row.dataset.userId = member.id;
        if (!self) { row.title = '雙擊開始私人聊天'; row.addEventListener('dblclick',()=>window.dispatchEvent(new CustomEvent('starchat-private',{detail:member.id}))); }
        row.addEventListener("click",()=>{window.selectedMember=member;});

        const indicator = document.createElement(
            "span"
        );

        indicator.className = member.online
            ? "presence-dot online-dot"
            : "presence-dot offline-dot";

        const tag = document.createElement("span");

        tag.className = "member-tag";

        if (self) {
            tag.textContent = "自己";
        } else {
            tag.textContent = member.online
                ? "在線"
                : "離線";
        }

        row.appendChild(avatar);
        row.appendChild(name);
        row.appendChild(tag);
        row.appendChild(indicator);

        return row;
    }


    function renderMembers(data) {

        const members = Array.isArray(data.members)
            ? data.members
            : [];

        const online = members.filter(
            member => member.online
        );

        const offline = members.filter(
            member => !member.online
        );

        online.sort((a, b) => {

            if (a.id === window.starChatUserId) {
                return -1;
            }

            if (b.id === window.starChatUserId) {
                return 1;
            }

            return a.nickname.localeCompare(
                b.nickname
            );
        });

        area.replaceChildren();

        count.textContent = data.online_count;

        area.appendChild(
            createHeading(
                "線上成員 — " + online.length
            )
        );

        online.forEach(member => {

            area.appendChild(
                createMember(member)
            );

        });

        area.appendChild(
            createHeading(
                "離線成員 — " + offline.length
            )
        );

        offline.forEach(member => {

            area.appendChild(
                createMember(member)
            );

        });

        status.textContent =
            "已連線｜線上 " +
            data.online_count +
            " 人｜共 " +
            data.total_count +
            " 人";

        status.className =
            "connection-status connected";
    }


    function addSystemMessage(
        message,
        type = "normal",
        time = null
    ) {

        const empty = document.querySelector(
            "#emptyChat"
        );

        if (empty) {
            empty.remove();
        }

        const row = document.createElement("div");

        row.className =
            "system-msg system-" + type;

        const now = time ||
            new Date().toLocaleTimeString(
                "zh-TW",
                {
                    hour12: false
                }
            );

        row.textContent =
            "[" + now + "] 系統：" + message;

        chatMessages.appendChild(row);

        chatMessages.scrollTop =
            chatMessages.scrollHeight;
    }


    function setConnection(connected, text) {

        status.textContent = text;

        status.className = connected
            ? "connection-status connected"
            : "connection-status disconnected";

        sendButton.disabled = !connected;

        messageInput.disabled = !connected;

        if (!connected) {

            count.textContent = "—";

            area.replaceChildren();

            area.appendChild(
                createHeading("成員狀態暫時無法取得")
            );
        }
    }


    function onConnected() {

        setConnection(
            true,
            "已連線，正在同步成員..."
        );

        if (wasConnected) {

            addSystemMessage(
                "已重新連線至伺服器",
                "join"
            );

        } else {

            addSystemMessage(
                "已成功連線至伺服器",
                "join"
            );
        }

        wasConnected = true;

        socket.emit("request_members");
    }


    socket.on("member_list", function (data) {

        renderMembers(data);

    });


    socket.on("online_count", function (data) {

        count.textContent = data.count;

    });


    socket.on("user_joined", function (data) {

        addSystemMessage(
            data.message,
            "join",
            data.time
        );

    });


    socket.on("user_left", function (data) {

        addSystemMessage(
            data.message,
            "leave",
            data.time
        );

    });


    socket.on("connect", onConnected);


    socket.on("disconnect", function (reason) {

        setConnection(
            false,
            "與伺服器連線中斷"
        );

        addSystemMessage(
            "與伺服器連線中斷",
            "error"
        );

        if (reason === "io server disconnect") {

            status.textContent =
                "連線已被伺服器中止，請重新登入";
        }

    });


    socket.io.on("reconnect_attempt", function () {

        setConnection(
            false,
            "正在嘗試重新連線..."
        );

    });


    socket.on("connect_error", function () {

        setConnection(
            false,
            "連線失敗，請檢查伺服器或登入狀態"
        );

    });


    setConnection(
        false,
        "正在連線..."
    );

    if (socket.connected) {
        onConnected();
    }

})();
