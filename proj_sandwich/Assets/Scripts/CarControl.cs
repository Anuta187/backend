using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Networking;
using System.Collections;

public class CarControl : MonoBehaviour
{
    public Button Button_forward;
    public Button Button_backward;
    public Button Button_left;
    public Button Button_right;

    
    private string serverUrl = "http://192.168.1.181:8000/command"; //IP respberry

    void Start()
    {
        Button_forward.onClick.AddListener(() => OnButtonPress("forward"));
        Button_backward.onClick.AddListener(() => OnButtonPress("back"));
        Button_left.onClick.AddListener(() => OnButtonPress("left"));
        Button_right.onClick.AddListener(() => OnButtonPress("right"));
    }

    void OnButtonPress(string direction)
    {
        Debug.Log("Button pressed: " + direction);
        StartCoroutine(SendCommand(direction));
    }

    IEnumerator SendCommand(string command)
    {
        UnityWebRequest www = new UnityWebRequest(serverUrl, "POST");
        byte[] bodyRaw = System.Text.Encoding.UTF8.GetBytes(command);
        www.uploadHandler = new UploadHandlerRaw(bodyRaw);
        www.downloadHandler = new DownloadHandlerBuffer();
        www.SetRequestHeader("Content-Type", "text/plain");

        yield return www.SendWebRequest();

        if (www.result == UnityWebRequest.Result.Success)
        {
            Debug.Log("Command sent: " + command);
        }
        else
        {
            Debug.LogWarning("Failed to send command: " + www.error);
        }
    }
}